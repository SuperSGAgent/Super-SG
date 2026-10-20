from __future__ import annotations

import os
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from api.domain.rollouts import next_phase
from api.persistence.models import (
    AdminGovernanceAudit,
    AgentEvaluationRun,
    AgentRelease,
    AgentReleaseAudit,
    AgentRollout,
    AgentRolloutObservation,
    UserTask,
)
from api.persistence.session import SessionFactory
from api.security.auth import AuthenticatedPrincipal, authorize_admin_release
from api.services.governance import safe_audit_details
from api.services.rollouts import rollout_gate

router = APIRouter(prefix="/api/v1/admin/rollouts", tags=["admin-rollouts"])
ReleaseAdmin = Annotated[AuthenticatedPrincipal, Depends(authorize_admin_release)]


def db_session():
    with SessionFactory() as session:
        yield session


Db = Annotated[Session, Depends(db_session)]


class RolloutCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    release_id: uuid.UUID
    authorized_task_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    shadow_percent: int = Field(default=100, ge=1, le=100)
    canary_percent: int = Field(default=10, ge=1, le=50)
    minimum_samples: int = Field(default=10, ge=10, le=10_000)
    reason: str = Field(min_length=8, max_length=500)


class RolloutTransition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=8, max_length=500)


def _response(item: AgentRollout) -> dict[str, object]:
    return {
        "id": str(item.id),
        "release_id": str(item.release_id),
        "baseline_release_id": str(item.baseline_release_id),
        "phase": item.phase,
        "status": item.status,
        "authorized_task_ids": item.authorized_task_ids,
        "shadow_percent": item.shadow_percent,
        "canary_percent": item.canary_percent,
        "minimum_samples": item.minimum_samples,
        "metrics": item.metrics,
        "source_sha": item.source_sha,
        "database_revision": item.database_revision,
        "provider": item.provider,
        "created_by": item.created_by,
        "reason": item.reason,
        "phase_started_at": item.phase_started_at,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
        "completed_at": item.completed_at,
    }


@router.get("")
def list_rollouts(_principal: ReleaseAdmin, session: Db) -> list[dict[str, object]]:
    return [
        _response(item)
        for item in session.scalars(
            select(AgentRollout).order_by(AgentRollout.created_at.desc()).limit(100)
        ).all()
    ]


@router.get("/{rollout_id}/observations")
def list_observations(
    rollout_id: uuid.UUID, _principal: ReleaseAdmin, session: Db
) -> list[dict[str, object]]:
    if session.get(AgentRollout, rollout_id) is None:
        raise HTTPException(status_code=404, detail={"code": "ROLLOUT.NOT_FOUND"})
    return [
        {
            "id": str(item.id),
            "mode": item.mode,
            "release_id": str(item.release_id),
            "model": item.model,
            "workflow_run_id": str(item.workflow_run_id),
            "success": item.success,
            "structured_success": item.structured_success,
            "tool_success": item.tool_success,
            "hard_violation": item.hard_violation,
            "unsupported_claim": item.unsupported_claim,
            "quality_evidence": item.quality_evidence,
            "latency_ms": item.latency_ms,
            "total_tokens": item.total_tokens,
            "input_tokens": item.input_tokens,
            "output_tokens": item.output_tokens,
            "error_code": item.error_code,
            "created_at": item.created_at,
        }
        for item in session.scalars(
            select(AgentRolloutObservation)
            .where(AgentRolloutObservation.rollout_id == rollout_id)
            .order_by(AgentRolloutObservation.created_at.desc())
            .limit(500)
        ).all()
    ]


@router.post("")
def create_rollout(
    command: RolloutCreate, principal: ReleaseAdmin, session: Db
) -> dict[str, object]:
    if session.scalar(select(AgentRollout).where(AgentRollout.status == "running")):
        raise HTTPException(status_code=409, detail={"code": "ROLLOUT.ALREADY_RUNNING"})
    release = session.get(AgentRelease, command.release_id)
    baseline = session.scalar(
        select(AgentRelease).where(
            AgentRelease.is_default.is_(True), AgentRelease.status == "active"
        )
    )
    latest = session.scalar(
        select(AgentEvaluationRun)
        .where(AgentEvaluationRun.release_id == command.release_id)
        .order_by(AgentEvaluationRun.created_at.desc())
        .limit(1)
    )
    if release is None or release.status != "staged":
        raise HTTPException(status_code=409, detail={"code": "ROLLOUT.RELEASE_NOT_STAGED"})
    if baseline is None or baseline.id == release.id:
        raise HTTPException(status_code=409, detail={"code": "ROLLOUT.BASELINE_REQUIRED"})
    latest_metrics = dict(latest.metrics or {}) if latest else {}
    if (
        latest is None
        or latest.status != "passed"
        or "golden" not in latest.dataset_version.lower()
        or int(latest_metrics.get("scenario_count") or 0) < 10
    ):
        raise HTTPException(status_code=409, detail={"code": "ROLLOUT.EVALUATION_REQUIRED"})
    task_ids = list(dict.fromkeys(str(item) for item in command.authorized_task_ids))
    existing = {
        str(item)
        for item in session.scalars(
            select(UserTask.id).where(UserTask.id.in_(command.authorized_task_ids))
        ).all()
    }
    if existing != set(task_ids):
        raise HTTPException(status_code=409, detail={"code": "ROLLOUT.TASK_SCOPE_INVALID"})
    item = AgentRollout(
        release_id=release.id,
        baseline_release_id=baseline.id,
        phase="shadow",
        status="running",
        authorized_task_ids=task_ids,
        shadow_percent=command.shadow_percent,
        canary_percent=command.canary_percent,
        minimum_samples=command.minimum_samples,
        source_sha=_runtime_source_sha(),
        database_revision=_database_revision(session),
        provider=str(release.model_profile_snapshot.get("provider_type") or "unknown"),
        created_by=principal.subject,
        reason=command.reason,
    )
    session.add(item)
    session.flush()
    _audit(session, item, principal.subject, "rollout_started", command.reason, {"phase": "shadow"})
    session.commit()
    session.refresh(item)
    return _response(item)


@router.post("/{rollout_id}/advance")
def advance_rollout(
    rollout_id: uuid.UUID,
    command: RolloutTransition,
    principal: ReleaseAdmin,
    session: Db,
) -> dict[str, object]:
    item = session.scalar(
        select(AgentRollout).where(AgentRollout.id == rollout_id).with_for_update()
    )
    if item is None or item.status != "running":
        raise HTTPException(status_code=409, detail={"code": "ROLLOUT.NOT_RUNNING"})
    metrics = rollout_gate(session, item)
    if not metrics["gate_passed"]:
        session.commit()
        raise HTTPException(
            status_code=409,
            detail={"code": "ROLLOUT.GATE_FAILED", "failures": metrics["failures"]},
        )
    target = next_phase(item.phase)
    previous_phase = item.phase
    item.phase = target.value
    item.phase_started_at = datetime.now(UTC)
    if target.value == "completed":
        _activate(session, item, principal.subject, command.reason)
        item.status = "completed"
        item.completed_at = datetime.now(UTC)
    _audit(
        session,
        item,
        principal.subject,
        "rollout_advanced",
        command.reason,
        {"from": previous_phase, "to": item.phase, "metrics": metrics},
    )
    session.commit()
    session.refresh(item)
    return _response(item)


@router.post("/{rollout_id}/rollback")
def rollback_rollout(
    rollout_id: uuid.UUID,
    command: RolloutTransition,
    principal: ReleaseAdmin,
    session: Db,
) -> dict[str, object]:
    item = session.scalar(
        select(AgentRollout).where(AgentRollout.id == rollout_id).with_for_update()
    )
    if item is None or item.status not in {"running", "completed"}:
        raise HTTPException(status_code=409, detail={"code": "ROLLOUT.NOT_ROLLBACKABLE"})
    baseline = session.get(AgentRelease, item.baseline_release_id)
    target = session.get(AgentRelease, item.release_id)
    if baseline is None or target is None:
        raise HTTPException(status_code=409, detail={"code": "ROLLOUT.RELEASE_MISSING"})
    session.execute(update(AgentRelease).values(is_default=False))
    baseline.is_default = True
    baseline.status = "active"
    baseline.activated_by = principal.subject
    baseline.activated_at = datetime.now(UTC)
    target.is_default = False
    target.status = "staged"
    item.phase = "rolled_back"
    item.status = "rolled_back"
    item.completed_at = datetime.now(UTC)
    _audit(session, item, principal.subject, "rollout_rolled_back", command.reason, {})
    session.commit()
    session.refresh(item)
    return _response(item)


def _activate(session: Session, rollout: AgentRollout, actor: str, reason: str) -> None:
    target = session.get(AgentRelease, rollout.release_id)
    baseline = session.get(AgentRelease, rollout.baseline_release_id)
    if target is None or baseline is None:
        raise HTTPException(status_code=409, detail={"code": "ROLLOUT.RELEASE_MISSING"})
    session.execute(update(AgentRelease).values(is_default=False))
    baseline.status = "staged"
    target.is_default = True
    target.status = "active"
    target.activated_by = actor
    target.activated_at = datetime.now(UTC)
    session.add(
        AgentReleaseAudit(
            release_id=target.id,
            action="activated_after_rollout",
            actor=actor,
            reason=reason,
            details={"rollout_id": str(rollout.id)},
        )
    )


def _audit(
    session: Session,
    rollout: AgentRollout,
    actor: str,
    action: str,
    reason: str,
    details: dict[str, object],
) -> None:
    session.add(
        AdminGovernanceAudit(
            action=action,
            actor=actor,
            reason=reason,
            target_type="agent_rollout",
            target_id=str(rollout.id),
            details=safe_audit_details(details),
        )
    )


def _runtime_source_sha() -> str:
    configured = os.getenv("SUPER_SG_RELEASE_SHA", "").strip().lower()
    if configured:
        if len(configured) != 40 or any(char not in "0123456789abcdef" for char in configured):
            raise HTTPException(status_code=503, detail={"code": "ROLLOUT.SOURCE_SHA_INVALID"})
        return configured
    try:
        return subprocess.check_output(
            ["git", "-C", str(Path(__file__).resolve().parents[5]), "rev-parse", "HEAD"],
            text=True,
            timeout=2,
        ).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(status_code=503, detail={"code": "ROLLOUT.SOURCE_SHA_UNAVAILABLE"}) from exc


def _database_revision(session: Session) -> str:
    revisions = session.scalars(text("SELECT version_num FROM alembic_version ORDER BY version_num")).all()
    if not revisions:
        raise HTTPException(status_code=503, detail={"code": "ROLLOUT.DATABASE_REVISION_UNAVAILABLE"})
    return ",".join(str(item) for item in revisions)

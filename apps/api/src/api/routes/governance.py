from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.domain.governance import RUNTIME_CONTROL_KEYS
from api.persistence.models import (
    AdminGovernanceAudit,
    AgentRuntimeControl,
    ListingSearchDocument,
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
)
from api.persistence.session import SessionFactory
from api.security.auth import (
    AuthenticatedPrincipal,
    authorize_admin_audit,
    authorize_admin_release,
)
from api.services.governance import controls, safe_audit_details, usage_summary

router = APIRouter(prefix="/api/v1/admin/governance", tags=["admin-governance"])


def governance_session():
    with SessionFactory() as session:
        yield session


Db = Annotated[Session, Depends(governance_session)]
AuditAdmin = Annotated[AuthenticatedPrincipal, Depends(authorize_admin_audit)]
ReleaseAdmin = Annotated[AuthenticatedPrincipal, Depends(authorize_admin_release)]


class RuntimeControlInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    monthly_token_budget: int | None = Field(default=None, ge=1)
    monthly_cost_microusd_budget: int | None = Field(default=None, ge=1)
    reason: str = Field(min_length=8, max_length=500)


class RerunInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=8, max_length=500)


def _control_response(item: AgentRuntimeControl) -> dict[str, Any]:
    return {
        "control_key": item.control_key,
        "enabled": item.enabled,
        "monthly_token_budget": item.monthly_token_budget,
        "monthly_cost_microusd_budget": item.monthly_cost_microusd_budget,
        "updated_by": item.updated_by,
        "reason": item.reason,
        "updated_at": item.updated_at,
    }


@router.get("/controls")
def list_controls(_principal: AuditAdmin, session: Db) -> list[dict[str, Any]]:
    state = controls(session)
    return [_control_response(state[key]) for key in sorted(state)]


@router.put("/controls/{control_key}")
def update_control(
    control_key: str,
    command: RuntimeControlInput,
    principal: ReleaseAdmin,
    session: Db,
) -> dict[str, Any]:
    if control_key not in RUNTIME_CONTROL_KEYS:
        raise HTTPException(
            status_code=404, detail={"code": "GOVERNANCE.CONTROL_NOT_FOUND"}
        )
    item = session.get(AgentRuntimeControl, control_key)
    if item is None:
        raise HTTPException(
            status_code=404, detail={"code": "GOVERNANCE.CONTROL_NOT_FOUND"}
        )
    before = _control_response(item)
    item.enabled = command.enabled
    item.monthly_token_budget = command.monthly_token_budget
    item.monthly_cost_microusd_budget = command.monthly_cost_microusd_budget
    item.updated_by = principal.subject
    item.reason = command.reason
    session.add(
        AdminGovernanceAudit(
            action="runtime_control_updated",
            actor=principal.subject,
            reason=command.reason,
            target_type="runtime_control",
            target_id=control_key,
            details=safe_audit_details(
                {
                    "before": before,
                    "after": {
                        "enabled": item.enabled,
                        "monthly_token_budget": item.monthly_token_budget,
                        "monthly_cost_microusd_budget": item.monthly_cost_microusd_budget,
                    },
                }
            ),
        )
    )
    session.commit()
    session.refresh(item)
    return _control_response(item)


@router.get("/usage")
def get_usage(_principal: AuditAdmin, session: Db) -> dict[str, Any]:
    usage = usage_summary(session)
    completion = controls(session).get("llm.completion")
    return {
        **usage.__dict__,
        "monthly_token_budget": completion.monthly_token_budget
        if completion
        else None,
        "monthly_cost_microusd_budget": completion.monthly_cost_microusd_budget
        if completion
        else None,
    }


@router.get("/data-quality")
def get_data_quality(_principal: AuditAdmin, session: Db) -> dict[str, Any]:
    eligible = (
        ListingSearchDocument.publication_status == "published",
        ListingSearchDocument.lifecycle_status == "active",
    )
    row = session.execute(
        select(
            func.count().label("total"),
            func.count().filter(ListingSearchDocument.monthly_rent_sgd.is_(None)).label("missing_rent"),
            func.count().filter(ListingSearchDocument.description.is_(None)).label("missing_description"),
            func.count().filter(ListingSearchDocument.latitude.is_(None)).label("missing_geo"),
            func.count().filter(ListingSearchDocument.postal_code.is_(None)).label("missing_postal"),
            func.count().filter(ListingSearchDocument.has_media.is_(False)).label("missing_media"),
            func.max(ListingSearchDocument.projected_at).label("last_projected_at"),
        ).where(*eligible)
    ).mappings().one()
    return {key: value for key, value in row.items()}


def _turn_response(
    turn: RentalPreferenceTurn,
    run: RentalWorkflowRun | None,
    events: list[RentalWorkflowEvent],
    tools: list[RentalWorkflowToolRun],
) -> dict[str, Any]:
    model_event = next(
        (item for item in events if item.event_type == "model.completed"), None
    )
    usage = dict((model_event.payload if model_event else {}).get("usage") or {})
    operations = list((turn.patch or {}).get("operations") or [])
    latency_ms = None
    if run and run.completed_at:
        latency_ms = max(
            0, int((run.completed_at - run.created_at).total_seconds() * 1000)
        )
    return {
        "turn_id": str(turn.id),
        "task_id": str(turn.task_id),
        "workflow_run_id": str(turn.workflow_run_id)
        if turn.workflow_run_id
        else None,
        "sequence": turn.sequence,
        "base_preference_revision": turn.base_preference_revision,
        "resulting_preference_revision": turn.resulting_preference_revision,
        "changed_fields": [
            str(item.get("field")) for item in operations if isinstance(item, dict)
        ],
        "model": turn.model,
        "release_id": str(turn.release_id) if turn.release_id else None,
        "fallback_used": turn.fallback_used,
        "usage": usage,
        "latency_ms": latency_ms,
        "run_status": run.status if run else None,
        "phase": run.phase if run else None,
        "tools": [
            {
                "name": item.tool_name,
                "version": item.tool_version,
                "status": item.status,
                "error_code": item.error_code,
                "result_keys": sorted((item.result or {}).keys()),
            }
            for item in tools
        ],
        "created_at": turn.created_at,
    }


@router.get("/turns")
def list_turns(
    _principal: AuditAdmin,
    session: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[dict[str, Any]]:
    turns = session.scalars(
        select(RentalPreferenceTurn)
        .order_by(RentalPreferenceTurn.created_at.desc())
        .limit(limit)
    ).all()
    run_ids = {item.workflow_run_id for item in turns if item.workflow_run_id}
    runs = (
        {
            item.id: item
            for item in session.scalars(
                select(RentalWorkflowRun).where(RentalWorkflowRun.id.in_(run_ids))
            ).all()
        }
        if run_ids
        else {}
    )
    events: dict[uuid.UUID, list[RentalWorkflowEvent]] = {
        run_id: [] for run_id in run_ids
    }
    tools: dict[uuid.UUID, list[RentalWorkflowToolRun]] = {
        run_id: [] for run_id in run_ids
    }
    if run_ids:
        for item in session.scalars(
            select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id.in_(run_ids))
        ).all():
            events[item.run_id].append(item)
        for item in session.scalars(
            select(RentalWorkflowToolRun).where(
                RentalWorkflowToolRun.run_id.in_(run_ids)
            )
        ).all():
            tools[item.run_id].append(item)
    return [
        _turn_response(
            turn,
            runs.get(turn.workflow_run_id),
            events.get(turn.workflow_run_id, []),
            tools.get(turn.workflow_run_id, []),
        )
        for turn in turns
    ]


@router.get("/runs/{run_id}/replay")
def replay_run(
    run_id: uuid.UUID, _principal: AuditAdmin, session: Db
) -> dict[str, Any]:
    run = session.get(RentalWorkflowRun, run_id)
    if run is None:
        raise HTTPException(
            status_code=404, detail={"code": "WORKFLOW.RUN_NOT_FOUND"}
        )
    events = session.scalars(
        select(RentalWorkflowEvent)
        .where(RentalWorkflowEvent.run_id == run.id)
        .order_by(RentalWorkflowEvent.sequence)
    ).all()
    return {
        "run_id": str(run.id),
        "task_id": str(run.task_id),
        "status": run.status,
        "phase": run.phase,
        "release_id": str(run.release_id) if run.release_id else None,
        "events": [
            {
                "sequence": item.sequence,
                "event_type": item.event_type,
                "phase": item.phase,
                "payload": safe_audit_details(dict(item.payload or {})),
                "created_at": item.created_at,
            }
            for item in events
        ],
        "mode": "read_only",
    }


@router.post("/runs/{run_id}/rerun", status_code=201)
def rerun_read_only(
    run_id: uuid.UUID,
    command: RerunInput,
    principal: AuditAdmin,
    session: Db,
) -> dict[str, Any]:
    original = session.get(RentalWorkflowRun, run_id)
    if original is None:
        raise HTTPException(
            status_code=404, detail={"code": "WORKFLOW.RUN_NOT_FOUND"}
        )
    now = datetime.now(UTC)
    rerun_id = uuid.uuid4()
    rerun = RentalWorkflowRun(
        id=rerun_id,
        task_id=original.task_id,
        client_message_id=f"admin-read-only-rerun:{rerun_id}",
        request_hash=hashlib.sha256(f"{run_id}:{rerun_id}".encode()).hexdigest(),
        expected_preference_revision=original.resulting_preference_revision
        or original.expected_preference_revision,
        resulting_preference_revision=original.resulting_preference_revision,
        status="completed",
        phase="completed",
        max_tool_calls=1,
        tool_calls_used=0,
        time_budget_ms=1000,
        deadline_at=now + timedelta(seconds=1),
        attempt_count=1,
        next_event_sequence=3,
        release_id=original.release_id,
        response_payload={"mode": "read_only", "replay_of": str(original.id)},
        created_at=now,
        updated_at=now,
        completed_at=now,
    )
    session.add(rerun)
    session.add_all(
        [
            RentalWorkflowEvent(
                run_id=rerun.id,
                sequence=1,
                event_type="run.started",
                phase="understanding",
                payload={"mode": "read_only"},
            ),
            RentalWorkflowEvent(
                run_id=rerun.id,
                sequence=2,
                event_type="replay.completed",
                phase="completed",
                payload={"source_run_id": str(original.id), "writes_replayed": False},
            ),
        ]
    )
    session.add(
        AdminGovernanceAudit(
            action="read_only_rerun_created",
            actor=principal.subject,
            reason=command.reason,
            target_type="workflow_run",
            target_id=str(rerun.id),
            details={"source_run_id": str(original.id), "writes_replayed": False},
        )
    )
    session.commit()
    return {
        "run_id": str(rerun.id),
        "source_run_id": str(original.id),
        "mode": "read_only",
    }


@router.get("/audit")
def list_governance_audit(
    _principal: AuditAdmin,
    session: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[dict[str, Any]]:
    items = session.scalars(
        select(AdminGovernanceAudit)
        .order_by(AdminGovernanceAudit.created_at.desc())
        .limit(limit)
    ).all()
    return [
        {
            "id": str(item.id),
            "action": item.action,
            "actor": item.actor,
            "reason": item.reason,
            "target_type": item.target_type,
            "target_id": item.target_id,
            "details": safe_audit_details(dict(item.details or {})),
            "created_at": item.created_at,
        }
        for item in items
    ]

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domain.rollouts import assignment_bucket, evaluate_rollout_observations
from api.llm.releases import ResolvedAgentRelease, _resolved
from api.persistence.models import AgentRelease, AgentRollout, AgentRolloutObservation
from api.services.governance import assert_runtime_available


@dataclass(frozen=True)
class RolloutSelection:
    served: ResolvedAgentRelease
    rollout_id: UUID | None = None
    mode: str | None = None
    shadow: ResolvedAgentRelease | None = None


def active_rollout(session: Session) -> AgentRollout | None:
    return session.scalar(
        select(AgentRollout).where(AgentRollout.status == "running").with_for_update()
    )


def select_for_task(
    session: Session,
    *,
    task_id: UUID,
    baseline: ResolvedAgentRelease,
) -> RolloutSelection:
    rollout = active_rollout(session)
    if rollout is None or str(task_id) not in set(rollout.authorized_task_ids or []):
        return RolloutSelection(served=baseline)
    target = session.get(AgentRelease, rollout.release_id)
    baseline_model = session.get(AgentRelease, rollout.baseline_release_id)
    if target is None or baseline_model is None:
        return RolloutSelection(served=baseline)
    assert_runtime_available(session, str(target.model_profile_snapshot.get("provider_type") or ""))
    bucket = assignment_bucket(str(rollout.id), str(task_id))
    if rollout.phase == "shadow" and bucket < rollout.shadow_percent:
        return RolloutSelection(
            served=_resolved(baseline_model),
            rollout_id=rollout.id,
            mode="shadow",
            shadow=_resolved(target),
        )
    if rollout.phase == "canary" and bucket < rollout.canary_percent:
        return RolloutSelection(
            served=_resolved(target), rollout_id=rollout.id, mode="canary"
        )
    if rollout.phase == "production":
        return RolloutSelection(
            served=_resolved(target), rollout_id=rollout.id, mode="canary"
        )
    return RolloutSelection(served=_resolved(baseline_model))


def record_observation(
    session: Session,
    *,
    rollout_id: UUID,
    workflow_run_id: UUID,
    task_id: UUID,
    release_id: UUID,
    mode: str,
    model: str,
    success: bool,
    structured_success: bool | None = None,
    tool_success: bool | None = None,
    latency_ms: int,
    input_tokens: int | None,
    output_tokens: int | None,
    total_tokens: int | None,
    error_code: str | None = None,
) -> AgentRolloutObservation:
    observation = AgentRolloutObservation(
        rollout_id=rollout_id,
        workflow_run_id=workflow_run_id,
        task_id=task_id,
        release_id=release_id,
        model=model,
        mode=mode,
        success=success,
        structured_success=success if structured_success is None else structured_success,
        # Generation/format success does not measure tool execution or task quality.
        tool_success=tool_success,
        hard_violation=None,
        unsupported_claim=None,
        quality_evidence={},
        latency_ms=max(latency_ms, 0),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        estimated_cost_microusd=None,
        error_code=error_code,
    )
    session.add(observation)
    return observation


def rollout_gate(session: Session, rollout: AgentRollout) -> dict[str, Any]:
    rows = list(
        session.scalars(
            select(AgentRolloutObservation).where(
                AgentRolloutObservation.rollout_id == rollout.id,
                AgentRolloutObservation.mode
                == ("shadow" if rollout.phase == "shadow" else "canary"),
                AgentRolloutObservation.created_at >= rollout.phase_started_at,
            )
        ).all()
    )
    result = evaluate_rollout_observations(
        [
            {
                "success": item.success,
                "structured_success": item.structured_success,
                "tool_success": item.tool_success,
                "hard_violation": item.hard_violation,
                "unsupported_claim": item.unsupported_claim,
                "latency_ms": item.latency_ms,
            }
            for item in rows
        ],
        minimum_samples=rollout.minimum_samples,
        require_execution_quality=rollout.phase != "shadow",
    )
    rollout.metrics = {
        **result.metrics,
        "phase": rollout.phase,
        "gate_passed": result.passed,
        "failures": list(result.failures),
        "evaluated_at": datetime.now(UTC).isoformat(),
    }
    return rollout.metrics

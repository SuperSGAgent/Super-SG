from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import Enum
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domain.governance import RUNTIME_CONTROL_KEYS
from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.persistence.models import (
    AgentRelease,
    AgentRolloutObservation,
    AgentRuntimeControl,
    RentalWorkflowEvent,
    RentalWorkflowRun,
)


@dataclass(frozen=True)
class UsageSummary:
    month: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    estimated_cost_microusd: int | None
    unpriced_events: int
    event_count: int


def _month_bounds(now: datetime) -> tuple[datetime, datetime]:
    start = datetime(now.year, now.month, 1, tzinfo=UTC)
    day_count = monthrange(now.year, now.month)[1]
    end = datetime(now.year, now.month, day_count, 23, 59, 59, 999999, tzinfo=UTC)
    return start, end


def usage_summary(session: Session, now: datetime | None = None) -> UsageSummary:
    current = now or datetime.now(UTC)
    start, end = _month_bounds(current)
    rows = session.execute(
        select(RentalWorkflowEvent, RentalWorkflowRun.release_id)
        .join(RentalWorkflowRun, RentalWorkflowRun.id == RentalWorkflowEvent.run_id)
        .where(
            RentalWorkflowEvent.event_type == "model.completed",
            RentalWorkflowEvent.created_at >= start,
            RentalWorkflowEvent.created_at <= end,
        )
    ).all()
    release_ids = {release_id for _, release_id in rows if release_id is not None}
    releases = {
        item.id: item
        for item in session.scalars(
            select(AgentRelease).where(AgentRelease.id.in_(release_ids))
        ).all()
    } if release_ids else {}
    input_tokens = output_tokens = total_tokens = cost = unpriced = 0
    for event, release_id in rows:
        payload = dict(event.payload or {})
        usage = dict(payload.get("usage") or {})
        input_count = int(usage.get("input_tokens") or 0)
        output_count = int(usage.get("output_tokens") or 0)
        input_tokens += input_count
        output_tokens += output_count
        total_tokens += int(usage.get("total_tokens") or input_count + output_count)
        release = releases.get(release_id)
        pricing = _pricing_for_model(release, str(payload.get("model") or ""))
        if pricing is None:
            unpriced += 1
            continue
        cost += (
            input_count * pricing[0] + output_count * pricing[1]
        ) // 1_000_000
    shadow_rows = list(
        session.scalars(
            select(AgentRolloutObservation).where(
                AgentRolloutObservation.mode == "shadow",
                AgentRolloutObservation.created_at >= start,
                AgentRolloutObservation.created_at <= end,
            )
        ).all()
    )
    shadow_release_ids = {item.release_id for item in shadow_rows}
    shadow_releases = {
        item.id: item
        for item in session.scalars(
            select(AgentRelease).where(AgentRelease.id.in_(shadow_release_ids))
        ).all()
    } if shadow_release_ids else {}
    for item in shadow_rows:
        input_count = int(item.input_tokens or 0)
        output_count = int(item.output_tokens or 0)
        input_tokens += input_count
        output_tokens += output_count
        total_tokens += int(item.total_tokens or input_count + output_count)
        pricing = _pricing_for_model(shadow_releases.get(item.release_id), item.model)
        if pricing is None:
            unpriced += 1
            continue
        cost += (input_count * pricing[0] + output_count * pricing[1]) // 1_000_000
    return UsageSummary(
        month=start.strftime("%Y-%m"),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        estimated_cost_microusd=None if unpriced else cost,
        unpriced_events=unpriced,
        event_count=len(rows) + len(shadow_rows),
    )


def _pricing_for_model(
    release: AgentRelease | None, model: str
) -> tuple[int, int] | None:
    if release is None:
        return None
    snapshots = (
        release.model_profile_snapshot,
        release.fallback_model_profile_snapshot,
    )
    for snapshot in snapshots:
        if snapshot and snapshot.get("model") == model:
            pricing = dict(snapshot.get("pricing") or {})
            input_rate = pricing.get("input_microusd_per_million_tokens")
            output_rate = pricing.get("output_microusd_per_million_tokens")
            if isinstance(input_rate, int) and isinstance(output_rate, int):
                return input_rate, output_rate
    return None


def controls(session: Session) -> dict[str, AgentRuntimeControl]:
    return {
        item.control_key: item
        for item in session.scalars(select(AgentRuntimeControl)).all()
        if item.control_key in RUNTIME_CONTROL_KEYS
    }


def assert_runtime_available(session: Session, provider_type: str) -> None:
    state = controls(session)
    completion = state.get("llm.completion")
    provider = state.get(f"provider.{provider_type}")
    if completion is not None and not completion.enabled:
        raise LLMRuntimeError(LLMErrorCode.NOT_CONFIGURED)
    if provider is not None and not provider.enabled:
        raise LLMRuntimeError(LLMErrorCode.NOT_CONFIGURED)
    if completion is None:
        return
    usage = usage_summary(session)
    if (
        completion.monthly_token_budget is not None
        and usage.total_tokens >= completion.monthly_token_budget
    ):
        raise LLMRuntimeError(LLMErrorCode.RATE_LIMITED)
    if completion.monthly_cost_microusd_budget is not None:
        if usage.estimated_cost_microusd is None:
            raise LLMRuntimeError(LLMErrorCode.NOT_CONFIGURED)
        if usage.estimated_cost_microusd >= completion.monthly_cost_microusd_budget:
            raise LLMRuntimeError(LLMErrorCode.RATE_LIMITED)


def safe_audit_details(value: dict[str, Any]) -> dict[str, Any]:
    forbidden = {
        "api_key",
        "authorization",
        "client_secret",
        "prompt",
        "response_payload",
        "token",
        "user_message",
    }

    def scrub(item: Any) -> Any:
        if isinstance(item, dict):
            return {
                key: scrub(child)
                for key, child in item.items()
                if key.lower() not in forbidden
            }
        if isinstance(item, list):
            return [scrub(child) for child in item]
        if isinstance(item, (date, datetime)):
            return item.isoformat()
        if isinstance(item, (UUID, Enum)):
            return str(item)
        return item

    return scrub(value)

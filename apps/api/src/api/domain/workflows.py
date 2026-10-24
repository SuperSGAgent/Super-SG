from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from api.commute.domain import CommuteBatchRequest
from api.domain.journeys import JourneyToolInput
from api.domain.search import ListingSearchRequest


class WorkflowPhase(StrEnum):
    UNDERSTANDING = "understanding"
    VALIDATING = "validating"
    QUERYING = "querying"
    CLARIFYING = "clarifying"
    ENRICHING = "enriching"
    COMPARING = "comparing"
    RESPONDING = "responding"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorkflowStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ToolRunStatus(StrEnum):
    PROPOSED = "proposed"
    QUEUED = "queued"
    RUNNING = "running"
    RETRYABLE = "retryable"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    STALE = "stale"


TERMINAL_PHASES = {
    WorkflowPhase.COMPLETED,
    WorkflowPhase.FAILED,
    WorkflowPhase.CANCELLED,
}

ALLOWED_TRANSITIONS: dict[WorkflowPhase, frozenset[WorkflowPhase]] = {
    WorkflowPhase.UNDERSTANDING: frozenset(
        {WorkflowPhase.VALIDATING, WorkflowPhase.FAILED, WorkflowPhase.CANCELLED}
    ),
    WorkflowPhase.VALIDATING: frozenset(
        {
            WorkflowPhase.QUERYING,
            WorkflowPhase.CLARIFYING,
            WorkflowPhase.RESPONDING,
            WorkflowPhase.FAILED,
            WorkflowPhase.CANCELLED,
        }
    ),
    WorkflowPhase.QUERYING: frozenset(
        {
            WorkflowPhase.CLARIFYING,
            WorkflowPhase.ENRICHING,
            WorkflowPhase.COMPARING,
            WorkflowPhase.RESPONDING,
            WorkflowPhase.FAILED,
            WorkflowPhase.CANCELLED,
        }
    ),
    WorkflowPhase.CLARIFYING: frozenset(
        {WorkflowPhase.RESPONDING, WorkflowPhase.FAILED, WorkflowPhase.CANCELLED}
    ),
    WorkflowPhase.ENRICHING: frozenset(
        {
            WorkflowPhase.COMPARING,
            WorkflowPhase.RESPONDING,
            WorkflowPhase.FAILED,
            WorkflowPhase.CANCELLED,
        }
    ),
    WorkflowPhase.COMPARING: frozenset(
        {WorkflowPhase.RESPONDING, WorkflowPhase.FAILED, WorkflowPhase.CANCELLED}
    ),
    WorkflowPhase.RESPONDING: frozenset(
        {WorkflowPhase.COMPLETED, WorkflowPhase.FAILED, WorkflowPhase.CANCELLED}
    ),
    WorkflowPhase.COMPLETED: frozenset(),
    WorkflowPhase.FAILED: frozenset(),
    WorkflowPhase.CANCELLED: frozenset(),
}


class WorkflowError(RuntimeError):
    code = "WORKFLOW.ERROR"


class WorkflowNotFoundError(WorkflowError):
    code = "WORKFLOW.NOT_FOUND"


class WorkflowConflictError(WorkflowError):
    code = "WORKFLOW.CONFLICT"


class WorkflowInProgressError(WorkflowConflictError):
    code = "WORKFLOW.IN_PROGRESS"


class WorkflowTransitionError(WorkflowConflictError):
    code = "WORKFLOW.INVALID_TRANSITION"


class WorkflowBudgetError(WorkflowConflictError):
    code = "WORKFLOW.BUDGET_EXHAUSTED"


class UnknownToolError(WorkflowError):
    code = "WORKFLOW.UNKNOWN_TOOL"


class ToolPermissionError(WorkflowError):
    code = "WORKFLOW.TOOL_FORBIDDEN"


class ToolParameterError(WorkflowError):
    code = "WORKFLOW.TOOL_PARAMETERS_INVALID"


class StaleToolResultError(WorkflowConflictError):
    code = "WORKFLOW.STALE_RESULT"


class PreferencePatchToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patch: dict[str, Any]
    proposed_profile: str | None = None
    proposed_ready: bool = False


class ListingDetailToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    listing_id: UUID


class PreferenceSnapshotToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_pending_clarifications: bool = True


class CommuteComparisonToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offset: int = Field(default=0, ge=0, le=100000)
    limit: int = Field(default=4, ge=1, le=4)


class ListingSearchToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offset: int = Field(default=0, ge=0, le=100000)

    request: ListingSearchRequest


class ListingAmenityEnrichmentToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    listing_id: UUID
    radius_m: int = Field(default=1000, ge=100, le=5000)


class CommuteBatchToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request: CommuteBatchRequest


class PlaceInformationToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=120)


class ListingCommuteToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    listing_id: UUID
    destination: str | None = Field(default=None, min_length=1, max_length=500)


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    version: str
    allowed_phases: frozenset[WorkflowPhase]
    required_permission: str
    execution_mode: Literal["sync", "async"]
    parameters_model: type[BaseModel]
    timeout_ms: int
    max_attempts: int


TOOL_REGISTRY: dict[str, ToolDefinition] = {
    "commute.compare": ToolDefinition(
        name="commute.compare", version="1",
        allowed_phases=frozenset({WorkflowPhase.VALIDATING}),
        required_permission="listing:search", execution_mode="sync",
        parameters_model=CommuteComparisonToolInput, timeout_ms=30000, max_attempts=1,
    ),
    "journey.plan": ToolDefinition(
        name="journey.plan", version="1",
        allowed_phases=frozenset({WorkflowPhase.VALIDATING}),
        required_permission="listing:search", execution_mode="sync",
        parameters_model=JourneyToolInput, timeout_ms=7000, max_attempts=1,
    ),
    "commute.check": ToolDefinition(
        name="commute.check", version="1",
        allowed_phases=frozenset({WorkflowPhase.VALIDATING}),
        required_permission="listing:search", execution_mode="sync",
        parameters_model=ListingCommuteToolInput, timeout_ms=7000, max_attempts=1,
    ),
    "preferences.propose": ToolDefinition(
        name="preferences.propose", version="1",
        allowed_phases=frozenset({WorkflowPhase.VALIDATING}),
        required_permission="listing:search", execution_mode="sync",
        parameters_model=PreferencePatchToolInput, timeout_ms=5000, max_attempts=1,
    ),
    "listings.detail": ToolDefinition(
        name="listings.detail", version="1",
        allowed_phases=frozenset({WorkflowPhase.VALIDATING}),
        required_permission="listing:search", execution_mode="sync",
        parameters_model=ListingDetailToolInput, timeout_ms=5000, max_attempts=1,
    ),
    "places.lookup": ToolDefinition(
        name="places.lookup", version="1",
        allowed_phases=frozenset({WorkflowPhase.VALIDATING, WorkflowPhase.QUERYING, WorkflowPhase.COMPARING}),
        required_permission="listing:search", execution_mode="sync",
        parameters_model=PlaceInformationToolInput, timeout_ms=5000, max_attempts=1,
    ),
    "preferences.apply_patch": ToolDefinition(
        name="preferences.apply_patch",
        version="1",
        allowed_phases=frozenset({WorkflowPhase.VALIDATING}),
        required_permission="listing:search",
        execution_mode="sync",
        parameters_model=PreferencePatchToolInput,
        timeout_ms=5_000,
        max_attempts=1,
    ),
    # This deterministic read-only async tool proves the durable worker boundary.
    # Search and enrichment tools join the same registry in M05-M07.
    "preferences.snapshot": ToolDefinition(
        name="preferences.snapshot",
        version="1",
        allowed_phases=frozenset({WorkflowPhase.QUERYING}),
        required_permission="listing:search",
        execution_mode="async",
        parameters_model=PreferenceSnapshotToolInput,
        timeout_ms=5_000,
        max_attempts=3,
    ),
    "listings.search": ToolDefinition(
        name="listings.search",
        version="1",
        allowed_phases=frozenset({WorkflowPhase.VALIDATING, WorkflowPhase.QUERYING}),
        required_permission="listing:search",
        execution_mode="sync",
        parameters_model=ListingSearchToolInput,
        timeout_ms=30_000,
        max_attempts=1,
    ),
    "listings.enrich_amenities": ToolDefinition(
        name="listings.enrich_amenities",
        version="1",
        allowed_phases=frozenset({WorkflowPhase.ENRICHING}),
        required_permission="listing:search",
        execution_mode="async",
        parameters_model=ListingAmenityEnrichmentToolInput,
        timeout_ms=15_000,
        max_attempts=3,
    ),
    "routes.calculate_commutes": ToolDefinition(
        name="routes.calculate_commutes",
        version="1",
        allowed_phases=frozenset({WorkflowPhase.ENRICHING}),
        required_permission="listing:search",
        execution_mode="async",
        parameters_model=CommuteBatchToolInput,
        timeout_ms=45_000,
        max_attempts=3,
    ),
}


def require_transition(current: WorkflowPhase, target: WorkflowPhase) -> None:
    if target not in ALLOWED_TRANSITIONS[current]:
        raise WorkflowTransitionError(f"{current.value} -> {target.value}")


def validate_tool_proposal(
    *,
    name: str,
    phase: WorkflowPhase,
    permissions: set[str],
    parameters: dict[str, Any],
) -> tuple[ToolDefinition, BaseModel]:
    definition = TOOL_REGISTRY.get(name)
    if definition is None:
        raise UnknownToolError(name)
    if phase not in definition.allowed_phases:
        raise WorkflowTransitionError(
            f"tool {name} is not allowed during {phase.value}"
        )
    if definition.required_permission not in permissions:
        raise ToolPermissionError(definition.required_permission)
    try:
        parsed = definition.parameters_model.model_validate(parameters)
    except ValueError as exc:
        raise ToolParameterError(name) from exc
    return definition, parsed

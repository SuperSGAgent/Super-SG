from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from api.commute.domain import CommuteBatchRequest
from api.domain.commute_selection import CommuteSelection
from api.domain.journeys import JourneyToolInput
from api.domain.search import ListingSearchRequest
from api.platform.workflow_contracts import (
    ALLOWED_TRANSITIONS,
    TERMINAL_PHASES,
    StaleToolResultError,
    ToolDefinition,
    ToolParameterError,
    ToolPermissionError,
    ToolRegistry,
    ToolRunStatus,
    UnknownToolError,
    WorkflowBudgetError,
    WorkflowConflictError,
    WorkflowError,
    WorkflowInProgressError,
    WorkflowNotFoundError,
    WorkflowPhase,
    WorkflowStatus,
    WorkflowTransitionError,
    require_transition,
)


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


class CommuteComparisonToolInput(CommuteSelection):
    pass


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
    search_queries: tuple[Annotated[str, Field(min_length=1, max_length=120)], ...] = Field(default=(), max_length=2)


class ListingCommuteToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    listing_id: UUID
    destination: str | None = Field(default=None, min_length=1, max_length=500)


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


def validate_tool_proposal(*, name, phase, permissions, parameters):
    return ToolRegistry(TOOL_REGISTRY).validate(
        name=name, phase=phase, permissions=permissions, parameters=parameters)


__all__ = ['ALLOWED_TRANSITIONS', 'TERMINAL_PHASES', 'TOOL_REGISTRY', 'StaleToolResultError', 'ToolDefinition', 'ToolParameterError', 'ToolPermissionError', 'ToolRunStatus', 'UnknownToolError', 'WorkflowBudgetError', 'WorkflowConflictError', 'WorkflowError', 'WorkflowInProgressError', 'WorkflowNotFoundError', 'WorkflowPhase', 'WorkflowStatus', 'WorkflowTransitionError', 'require_transition', 'validate_tool_proposal']

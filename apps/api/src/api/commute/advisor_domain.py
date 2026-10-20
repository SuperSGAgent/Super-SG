"""User chooses journey inputs; backend chooses the qualified internal pool."""

from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field

from api.commute.domain import CommuteModel, RouteLeg, RouteMode
from api.domain.recommendations import RecommendationExperience

ROUTE_ADVISOR_VERSION = "advisor-route-v1"
ROUTE_ADVICE_VERSION = "renter-commute-advice-v2"


class AdvisorRouteRequest(CommuteModel):
    client_request_id: UUID
    task_id: UUID
    preference_revision: int = Field(ge=0)
    feedback_revision: int = Field(default=0, ge=0)
    destination_id: UUID
    mode: RouteMode
    time_semantics: Literal["depart_at"]
    travel_at: AwareDatetime
    timezone: Literal["Asia/Singapore"] = "Asia/Singapore"
    max_walk_distance_m: int = Field(default=1000, ge=100, le=5000)
    max_transfers: int = Field(default=2, ge=0, le=5)
    estimate_basis: Literal["explicit", "reference_weekday"] = "explicit"


class AdvisorRouteProgress(CommuteModel):
    id: UUID
    status: Literal["queued", "running", "completed", "failed", "stale"]
    preference_revision: int = Field(ge=0)
    feedback_revision: int = Field(default=0, ge=0)
    requested_candidates: int = Field(ge=0, le=10)
    completed_candidates: int = Field(ge=0, le=10)
    failed_candidates: int = Field(ge=0, le=10)
    created_at: AwareDatetime
    expires_at: AwareDatetime
    failure_code: str | None = None
    query: "AdvisorRouteQueryView"
    routes: tuple["PrivateRouteView", ...] = ()
    recommendation: RecommendationExperience | None = None


class AdvisorRouteQueryView(CommuteModel):
    mode: RouteMode
    time_semantics: Literal["depart_at"]
    travel_at: AwareDatetime
    timezone: Literal["Asia/Singapore"]
    max_walk_distance_m: int = Field(ge=100, le=5000)
    max_transfers: int = Field(ge=0, le=5)
    estimate_basis: Literal["explicit", "reference_weekday"] = "explicit"


class PrivateRouteView(CommuteModel):
    cache_id: UUID
    listing_id: UUID
    destination_id: UUID
    status: Literal["available", "unavailable"]
    mode: RouteMode
    time_semantics: Literal["depart_at"]
    travel_at: AwareDatetime
    timezone: Literal["Asia/Singapore"]
    max_walk_distance_m: int
    max_transfers: int
    total_seconds: int | None
    total_minutes: float | None
    walking_seconds: int | None
    transfers: int | None
    legs: tuple[RouteLeg, ...]
    provider: str
    provider_version: str
    queried_at: AwareDatetime
    expires_at: AwareDatetime
    stale: Literal[False]
    failure_code: str | None
    cache_hit: bool


AdvisorRouteProgress.model_rebuild()

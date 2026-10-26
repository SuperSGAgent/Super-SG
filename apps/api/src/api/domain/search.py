from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from api.domain.advisor_ranking import RankingComponent
from api.domain.candidate_evaluation import CandidateEvaluation
from api.domain.furnishing import normalize_furnishing
from api.domain.normalization import FieldStatus
from api.domain.preferences import PreferenceField, PreferenceImportance
from api.domain.rental_candidate_evidence import CandidateEvidence
from api.domain.rental_decision import AdvertisedPriceField
from api.domain.screening import CriterionDecision, ScreeningCriterion


class SearchModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


SEARCH_RULE_SET_VERSION = "m05-search-v1"
SEARCH_SCORE_VERSION = "m05-score-v4"


class GeoCircle(SearchModel):
    latitude: Decimal = Field(ge=Decimal("1.1"), le=Decimal("1.5"))
    longitude: Decimal = Field(ge=Decimal("103.5"), le=Decimal("104.1"))
    radius_m: int = Field(ge=100, le=50_000)


class ListingSearchRequest(SearchModel):
    advisor_policy: bool = False
    preference_importance: dict[PreferenceField, PreferenceImportance] = Field(
        default_factory=dict, max_length=40
    )
    priority: Literal["price", "comfort", "commute", "flexible"] | None = None
    criteria: tuple[ScreeningCriterion, ...] = ()
    locations: tuple[str, ...] = ()
    soft_locations: tuple[Annotated[str, Field(min_length=1, max_length=240)], ...] = (
        Field(default=(), max_length=20)
    )
    destination_anchors: tuple[
        Annotated[str, Field(min_length=1, max_length=240)], ...
    ] = Field(default=(), max_length=20)
    rental_mode: Literal["whole_unit", "shared"] | None = None
    require_media: bool = False
    geo_circle: GeoCircle | None = None
    include_unknown: bool = True
    cursor: str | None = Field(default=None, max_length=2048)
    rule_set_version: str = SEARCH_RULE_SET_VERSION
    limit: int = Field(default=50, ge=1, le=100)

    @model_validator(mode="after")
    def normalize_requirement_criteria(self) -> "ListingSearchRequest":
        # Compatibility callers transport original text; only the backend maps it.
        criteria = []
        for item in self.criteria:
            if item.type == "furnishing_requirement":
                if (
                    not isinstance(item.target, str)
                    or not 1 <= len(item.target.strip()) <= 240
                ):
                    raise ValueError("furnishing requirement must be bounded text")
                statuses = normalize_furnishing(item.target)
                item = ScreeningCriterion(
                    criterion_id=item.criterion_id,
                    kind=item.kind,
                    type="accepted_furnished_statuses" if statuses else "furnishing",
                    target=statuses or item.target,
                )
            criteria.append(item)
        self.criteria = tuple(criteria)
        return self


class CandidateEligibility(StrEnum):
    ELIGIBLE = "eligible"
    NEEDS_CONFIRMATION = "needs_confirmation"


class SearchReason(SearchModel):
    code: str
    field: str | None = None
    criterion_id: str | None = None
    explanation: str


class SearchFailureSummary(SearchModel):
    criterion_id: str
    criterion_type: str
    count: int
    reason_code: str = "CRITERION_NOT_SATISFIED"


class SearchLocationResolution(SearchModel):
    status: Literal["not_requested", "resolved", "text_address", "ambiguous"]
    requested: tuple[str, ...] = ()
    canonical_areas: tuple[str, ...] = ()
    search_terms: tuple[str, ...] = ()
    explanation: str | None = None


class SearchProjectionMetadata(SearchModel):
    projection_version: str
    document_count: int
    catalog_revision: str
    max_projection_lag_ms: int
    measured_at: datetime


class SearchScreening(SearchModel):
    listing_id: UUID
    observation_id: UUID
    rule_set_version: str
    decisions: tuple[CriterionDecision, ...]
    overall_hard_outcome: str
    soft_summary: dict[str, int]


class SearchMedia(SearchModel):
    media_type: str
    media_id: UUID | None = None
    url: str | None = None
    media_scope: str = "unit"
    source_url: str | None = None


class SearchListing(SearchModel):
    listing_id: UUID
    observation_id: UUID
    is_active: bool
    is_latest_observation: bool
    title: str | None = None
    description: str | None = None
    source_name: str
    source_url: str | None = None
    address: str | None = None
    property_type: str | None = None
    media: tuple[SearchMedia, ...] = ()
    monthly_rent_sgd: Decimal | None = None
    # Retain source-normalized amounts separately from party-comparable prices.
    advertised_price_fields: tuple[AdvertisedPriceField, ...] = Field(default=(), exclude=True)
    bedrooms: int | None = None
    bathrooms: Decimal | None = None
    floor_area_sqft: Decimal | None = None
    furnished_status: str | None = None
    availability_date: date | None = None
    availability_text: str | None = None
    max_occupants: int | None = None
    landlord_resident: bool | None = None
    two_occupants_allowed: bool | None = None
    two_occupant_rent_sgd: Decimal | None = None
    utilities_included: bool | None = None
    cooking_allowed: bool | None = None
    private_bathroom: bool | None = None
    field_statuses: dict[str, FieldStatus]
    screening: SearchScreening
    eligibility: CandidateEligibility
    deterministic_score: Decimal
    score_version: str = SEARCH_SCORE_VERSION
    match_reasons: tuple[SearchReason, ...] = ()
    missing_fields: tuple[str, ...] = ()
    hard_failure_reasons: tuple[SearchReason, ...] = ()
    diversity_group: str
    advisor_evidence: CandidateEvidence | None = None
    advisor_group: Literal["primary", "alternative", "pending"] | None = None
    advisor_evaluation: CandidateEvaluation | None = None
    ranking_policy_version: str | None = None
    ranking_components: tuple[RankingComponent, ...] = ()
    fact_observed_at: AwareDatetime | None = None
    rental_mode: Literal["whole_unit", "shared"] | None = None


class ListingSearchResult(SearchModel):
    rule_set_version: str
    total: int
    listings: tuple[SearchListing, ...]
    eligible_total: int = 0
    needs_confirmation_total: int = 0
    rejected_total: int = 0
    hard_failure_summary: tuple[SearchFailureSummary, ...] = ()
    location_resolution: SearchLocationResolution = Field(
        default_factory=lambda: SearchLocationResolution(status="not_requested")
    )
    soft_location_resolutions: tuple[SearchLocationResolution, ...] = ()
    projection: SearchProjectionMetadata | None = None
    next_cursor: str | None = None
    unavailable_dimensions: tuple[str, ...] = ()

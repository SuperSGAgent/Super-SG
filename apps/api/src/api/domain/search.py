from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from api.domain.normalization import FieldStatus
from api.domain.screening import (
    RULE_SET_VERSION,
    CriterionDecision,
    ScreeningCriterion,
)


class SearchModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ListingSearchRequest(SearchModel):
    criteria: tuple[ScreeningCriterion, ...] = ()
    locations: tuple[str, ...] = ()
    rental_mode: Literal["whole_unit", "shared"] | None = None
    require_media: bool = False
    rule_set_version: str = RULE_SET_VERSION
    limit: int = Field(default=50, ge=1, le=100)


class SearchScreening(SearchModel):
    listing_id: UUID
    observation_id: UUID
    rule_set_version: str
    decisions: tuple[CriterionDecision, ...]
    overall_hard_outcome: str
    soft_summary: dict[str, int]


class SearchMedia(SearchModel):
    media_type: str
    url: str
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
    bedrooms: int | None = None
    bathrooms: Decimal | None = None
    floor_area_sqft: Decimal | None = None
    furnished_status: str | None = None
    availability_date: date | None = None
    availability_text: str | None = None
    max_occupants: int | None = None
    field_statuses: dict[str, FieldStatus]
    screening: SearchScreening


class ListingSearchResult(SearchModel):
    rule_set_version: str
    total: int
    listings: tuple[SearchListing, ...]

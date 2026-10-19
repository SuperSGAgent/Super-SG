from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class EnrichmentModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PlaceCategory(StrEnum):
    HAWKER = "hawker"
    FOOD_COURT = "food_court"
    SUPERMARKET = "supermarket"
    MRT_ENTRANCE = "mrt_entrance"
    BUS_STOP = "bus_stop"


ALL_PLACE_CATEGORIES = tuple(category.value for category in PlaceCategory)


class AddressCandidate(EnrichmentModel):
    address: str = Field(min_length=1, max_length=500)
    postal_code: str | None = Field(default=None, pattern=r"^\d{6}$")
    latitude: float = Field(ge=1.1, le=1.5)
    longitude: float = Field(ge=103.5, le=104.1)
    block: str | None = None
    road: str | None = None
    building: str | None = None


class AddressResolution(EnrichmentModel):
    query_text: str = Field(min_length=1, max_length=500)
    standardized_address: str | None = Field(default=None, max_length=500)
    postal_code: str | None = Field(default=None, pattern=r"^\d{6}$")
    latitude: float | None = Field(default=None, ge=1.1, le=1.5)
    longitude: float | None = Field(default=None, ge=103.5, le=104.1)
    precision: Literal["postal", "building", "manual", "street", "area", "unresolved"]
    confidence: float | None = Field(default=None, ge=0, le=1)
    ambiguous: bool
    candidates: list[AddressCandidate] = Field(default_factory=list, max_length=5)
    provider: str = "onemap"
    provider_version: str = "common-elastic-v1"

    @model_validator(mode="after")
    def coordinate_pair(self) -> AddressResolution:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be supplied together")
        if self.ambiguous and self.latitude is not None:
            raise ValueError("ambiguous resolutions cannot publish coordinates")
        if self.latitude is not None and self.precision not in {
            "postal",
            "building",
            "manual",
        }:
            raise ValueError("coarse resolutions cannot publish property coordinates")
        return self


class ManualGeoCorrection(EnrichmentModel):
    standardized_address: str = Field(min_length=3, max_length=500)
    postal_code: str | None = Field(default=None, pattern=r"^\d{6}$")
    latitude: float = Field(ge=1.1, le=1.5)
    longitude: float = Field(ge=103.5, le=104.1)
    reason: str = Field(min_length=8, max_length=1000)


class PlaceRecordInput(EnrichmentModel):
    provider_place_id: str = Field(min_length=1, max_length=300)
    category: PlaceCategory
    name: str = Field(min_length=1, max_length=500)
    latitude: float = Field(ge=1.1, le=1.5)
    longitude: float = Field(ge=103.5, le=104.1)
    source_updated_at: datetime | None = None
    usable: bool = True
    raw_attributes: dict[str, str | int | float | bool | None] = Field(
        default_factory=dict
    )

    @field_validator("raw_attributes")
    @classmethod
    def bounded_attributes(
        cls, value: dict[str, str | int | float | bool | None]
    ) -> dict[str, str | int | float | bool | None]:
        if len(value) > 50:
            raise ValueError("raw_attributes supports at most 50 keys")
        return value


class PlaceSnapshotInput(EnrichmentModel):
    provider: str = Field(min_length=1, max_length=100)
    dataset_key: str = Field(min_length=1, max_length=200)
    snapshot_version: str = Field(min_length=1, max_length=200)
    status: str = Field(pattern=r"^(complete|partial|failed)$")
    covered_categories: list[PlaceCategory] = Field(max_length=5)
    source_updated_at: datetime | None = None
    expires_at: datetime
    records: list[PlaceRecordInput] = Field(default_factory=list, max_length=100_000)
    error_code: str | None = Field(default=None, max_length=200)
    source_checksum: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    source_release_at: datetime | None = None

    @model_validator(mode="after")
    def failed_snapshot_has_no_records(self) -> PlaceSnapshotInput:
        if self.status == "failed" and self.records:
            raise ValueError("failed snapshots cannot contain records")
        if self.status == "failed" and not self.error_code:
            raise ValueError("failed snapshots require error_code")
        if any(
            value is not None and value.tzinfo is None
            for value in (
                self.expires_at,
                self.source_updated_at,
                self.source_release_at,
            )
        ):
            raise ValueError("snapshot timestamps require timezone")
        return self


class AmenityRecomputeInput(EnrichmentModel):
    radius_m: int = Field(default=1000, ge=100, le=5000)

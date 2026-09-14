from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CommuteModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RouteMode(StrEnum):
    WALK = "walk"
    TRANSIT = "transit"


class TimeSemantics(StrEnum):
    DEPART_AT = "depart_at"
    ARRIVE_BY = "arrive_by"


class Coordinate(CommuteModel):
    latitude: float = Field(ge=1.1, le=1.5)
    longitude: float = Field(ge=103.5, le=104.1)


class RouteQuery(CommuteModel):
    origin: Coordinate
    destination: Coordinate
    mode: RouteMode
    time_semantics: TimeSemantics
    travel_at: datetime
    timezone: Literal["Asia/Singapore"] = "Asia/Singapore"
    max_walk_distance_m: int = Field(default=1000, ge=100, le=5000)
    max_transfers: int = Field(default=3, ge=0, le=5)
    num_itineraries: int = Field(default=3, ge=1, le=3)

    @model_validator(mode="after")
    def aware_time(self) -> RouteQuery:
        if self.travel_at.tzinfo is None or self.travel_at.utcoffset() is None:
            raise ValueError("travel_at must include a timezone offset")
        return self


class RouteLeg(CommuteModel):
    sequence: int = Field(ge=1)
    mode: str = Field(min_length=1, max_length=40)
    from_name: str | None = Field(default=None, max_length=240)
    to_name: str | None = Field(default=None, max_length=240)
    route_name: str | None = Field(default=None, max_length=120)
    agency_name: str | None = Field(default=None, max_length=120)
    duration_seconds: int = Field(ge=0)
    distance_meters: int = Field(ge=0)
    start_time: datetime | None = None
    end_time: datetime | None = None


class Itinerary(CommuteModel):
    total_seconds: int = Field(gt=0)
    total_distance_meters: int = Field(ge=0)
    walking_seconds: int = Field(ge=0)
    transfers: int = Field(ge=0)
    legs: tuple[RouteLeg, ...] = ()


class RouteResult(CommuteModel):
    status: Literal["available", "unavailable"]
    itineraries: tuple[Itinerary, ...] = ()
    provider: str
    provider_version: str
    queried_at: datetime
    request_id: str | None = Field(default=None, max_length=200)
    evidence: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def result_shape(self) -> RouteResult:
        if self.status == "available" and not self.itineraries:
            raise ValueError("available result requires an itinerary")
        if self.status == "unavailable" and self.itineraries:
            raise ValueError("unavailable result cannot contain itineraries")
        return self


class DestinationResolveRequest(CommuteModel):
    task_id: str = Field(min_length=36, max_length=36)
    kind: Literal["school", "workplace", "custom"]
    raw_text: str = Field(min_length=2, max_length=500)
    preference_revision: int = Field(ge=0)


class DestinationConfirmRequest(CommuteModel):
    candidate_index: int = Field(ge=0, le=4)
    preference_revision: int = Field(ge=0)


class CommuteBatchRequest(CommuteModel):
    task_id: str = Field(min_length=36, max_length=36)
    destination_id: str = Field(min_length=36, max_length=36)
    listing_ids: tuple[str, ...] = Field(min_length=1, max_length=20)
    mode: RouteMode = RouteMode.TRANSIT
    time_semantics: TimeSemantics
    travel_at: datetime
    timezone: Literal["Asia/Singapore"] = "Asia/Singapore"
    max_walk_distance_m: int = Field(default=1000, ge=100, le=5000)
    max_transfers: int = Field(default=3, ge=0, le=5)
    preference_revision: int = Field(ge=0)
    max_provider_calls: int = Field(default=5, ge=1, le=10)

    @model_validator(mode="after")
    def unique_listings_and_aware_time(self) -> CommuteBatchRequest:
        if len(set(self.listing_ids)) != len(self.listing_ids):
            raise ValueError("listing_ids must be unique")
        if self.travel_at.tzinfo is None or self.travel_at.utcoffset() is None:
            raise ValueError("travel_at must include a timezone offset")
        return self


def route_cache_key(query: RouteQuery, *, provider: str, provider_version: str) -> str:
    payload = {
        "origin": [round(query.origin.latitude, 6), round(query.origin.longitude, 6)],
        "destination": [
            round(query.destination.latitude, 6),
            round(query.destination.longitude, 6),
        ],
        "mode": query.mode.value,
        "time_semantics": query.time_semantics.value,
        "travel_at": query.travel_at.isoformat(),
        "timezone": query.timezone,
        "max_walk_distance_m": query.max_walk_distance_m,
        "max_transfers": query.max_transfers,
        "num_itineraries": query.num_itineraries,
        "provider": provider,
        "provider_version": provider_version,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()

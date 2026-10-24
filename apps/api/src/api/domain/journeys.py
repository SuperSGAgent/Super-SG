"""Temporary user-reported trips, never rental requirements/property facts."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class JourneyEndpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=240)
    evidence_quote: str = Field(min_length=1, max_length=500)


class JourneyState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    origin: JourneyEndpoint | None = None
    destination: JourneyEndpoint | None = None
    mode: Literal["transit", "walk", "drive", "cycle"] = "transit"
    time_semantics: Literal["depart_at", "arrive_by"] = "depart_at"
    travel_at: datetime | None = None

    @field_validator("travel_at")
    @classmethod
    def aware_time(cls, value):
        if value is not None and value.utcoffset() is None:
            raise ValueError("journey time must include timezone")
        return value


class PlanJourney(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: Literal["journey.plan"]
    origin: str | None = Field(
        default=None,
        min_length=1,
        max_length=240,
        description="User-reported trip origin, not a listing ID or rental search requirement. Omit to reuse this task's current temporary journey origin.",
    )
    destination: str | None = Field(
        default=None,
        min_length=1,
        max_length=240,
        description="Trip destination. Registered areas may use disclosed MRT references. Omit to reuse current temporary trip destination.",
    )
    origin_evidence: str | None = Field(
        default=None,
        min_length=1,
        max_length=500,
        description="Exact user quote from current/recent conversation supporting this endpoint. Needed for a normalized query not literally present in user text.",
    )
    destination_evidence: str | None = Field(
        default=None,
        min_length=1,
        max_length=500,
        description="Exact user endpoint/confirmation quote. Query normalization is temporary, NOT permission to edit rental requirements.",
    )
    mode: Literal["transit", "walk", "drive", "cycle"] | None = None
    time_semantics: Literal["depart_at", "arrive_by"] | None = None
    travel_at: datetime | None = None

    @field_validator("travel_at")
    @classmethod
    def aware_time(cls, value):
        return JourneyState.aware_time(value)


class JourneyToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    journey: JourneyState

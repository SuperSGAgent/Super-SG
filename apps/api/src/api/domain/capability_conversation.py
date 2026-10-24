"""Non-rental conversation wire and independently owned task state."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from api.commute.answer_contracts import ItineraryReference, RoutePlan, TravelReference
from api.domain.journeys import PlanJourney


class CapabilityMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=4000)
    client_message_id: str = Field(min_length=1, max_length=128)
    base_revision: int = Field(ge=0)


class JourneyAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reply: str = Field(min_length=1, max_length=4000)
    citations: tuple[str, ...] = Field(default=(), max_length=8)
    travel_references: tuple[TravelReference, ...] = Field(default=(), max_length=8)
    itinerary_references: tuple[ItineraryReference, ...] = Field(default=(), max_length=8)
    route_plans: tuple[RoutePlan, ...] = Field(default=(), max_length=3)


class JourneySegment(BaseModel):
    """Write each sentence once; server derives its exact provenance span."""
    model_config = ConfigDict(extra="forbid")
    kind: Literal["text", "summary", "option", "walking"]
    text: str = Field(min_length=1, max_length=1000)
    source: str | None = Field(default=None, max_length=80)
    itinerary_index: int | None = Field(default=None, ge=0, le=2)

    @model_validator(mode="after")
    def evidence_shape(self):
        if self.kind != "text" and not self.source:
            raise ValueError("route segment needs an observed source")
        if self.kind in {"option", "walking"} and self.itinerary_index is None:
            raise ValueError("option/walking needs actual itinerary index")
        if self.kind in {"text", "summary"} and self.itinerary_index is not None:
            raise ValueError("text/mean summary is not an itinerary")
        if self.kind == "text" and self.source is not None:
            raise ValueError("plain text does not attach route evidence")
        return self


class JourneyPresentation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(min_length=1, max_length=80)
    purpose: Literal["estimate", "options", "fastest", "fewest_transfers", "least_walking", "selected"]
    selection_quote: str | None = Field(default=None, max_length=500)


class JourneyWireAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["advice", "route_result", "needs_endpoint", "unavailable"]
    segments: tuple[JourneySegment, ...] = Field(min_length=1, max_length=8)
    presentations: tuple[JourneyPresentation, ...] = Field(default=(), max_length=3)

    @property
    def reply(self):
        return "\n".join(segment.text for segment in self.segments)


class JourneyWireStep(JourneyWireAnswer):
    action: Literal["tools", "answer"]
    calls: tuple[PlanJourney, ...] = Field(default=(), max_length=2)
    segments: tuple[JourneySegment, ...] = Field(default=(), max_length=8)

    @model_validator(mode="after")
    def consistent_wire(self):
        if self.action == "tools" and (not self.calls or self.segments or self.presentations):
            raise ValueError("tools requires calls only")
        if self.action == "answer" and (self.calls or not self.segments):
            raise ValueError("answer requires segments and no calls")
        if not {s.source for s in self.segments if s.source}.issubset({p.source for p in self.presentations}):
            raise ValueError("every route source needs a presentation purpose")
        return self

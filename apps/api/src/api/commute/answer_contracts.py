"""Typed numeric/itinerary attributions shared by every travel capability."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class TravelEvidenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReplySpan(TravelEvidenceModel):
    reply_start: int | None = Field(default=None, ge=0, description="Server-bound character offset; when supplied the exact span must match the reply.")
    reply_end: int | None = Field(default=None, ge=1)


def exact_reply_span(reply, ref, *, error):
    if ref.reply_start is not None or ref.reply_end is not None:
        start, end = ref.reply_start, ref.reply_end
        if start is None or end is None or not 0 <= start < end <= len(reply) or reply[start:end] != ref.text:
            raise ValueError(error)
        return start, end
    start = reply.find(ref.text)
    if start < 0 or reply.count(ref.text) != 1:
        raise ValueError(error)
    return start, start + len(ref.text)


class ItineraryReference(ReplySpan):
    text: str = Field(min_length=1, max_length=2000, description="Exact unique reply span explaining a real observed itinerary, with returned line/stop names.")
    source: str = Field(min_length=1, max_length=80)
    itinerary_index: int = Field(default=0, ge=0, le=2)
    leg_indices: tuple[int, ...] = Field(default=(), max_length=30, description="Zero-based actual provider leg indexes; omit to reference the full itinerary.")


class TravelReference(ReplySpan):
    text: str = Field(min_length=1, max_length=1000,
        description="Exact contiguous quoted span in reply containing the attributed numeric travel statement")
    kind: Literal["user_goal", "verified_measurement", "route_median", "route_mean"]
    metric: Literal["total", "walking"] = "total"
    itinerary_index: int | None = Field(default=None, ge=0, le=2)
    minutes: float = Field(gt=0, le=1440)
    source: str | None = None


class RoutePlan(TravelEvidenceModel):
    source: str = Field(min_length=1, max_length=80)
    purpose: Literal["estimate", "options", "fastest", "fewest_transfers", "least_walking", "selected"]
    itinerary_indices: tuple[int, ...] = Field(default=(), max_length=3)
    selection_quote: str | None = Field(default=None, min_length=1, max_length=500,
        description="For selected purpose: exact current user quote choosing an actual previously described route. Do not force the fastest route against the user's choice.")



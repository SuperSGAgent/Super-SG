from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from api.domain.search import SearchListing


class MatchingModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RentalRequirement(MatchingModel):
    name: str
    value: Any
    kind: str = Field(pattern="^(HARD|SOFT)$")


class MatchingDraft(MatchingModel):
    conversation_id: str
    revision: int = Field(default=0, ge=0)
    requirements: tuple[RentalRequirement, ...] = ()


class MatchingTurnRequest(MatchingModel):
    conversation_id: str
    turn_revision: int = Field(ge=1)
    message: str = Field(min_length=1, max_length=4000)
    draft: MatchingDraft | None = None


class MatchItem(MatchingModel):
    rank: int
    listing_id: UUID
    title: str | None
    monthly_rent_sgd: Decimal | None
    bedrooms: int | None
    bathrooms: Decimal | None
    furnished_status: str | None
    match_score: int = Field(ge=0, le=100)
    reasons: tuple[str, ...]


class MatchingTurnResponse(MatchingModel):
    action: str = Field(pattern="^(FOLLOW_UP|MATCHES|NO_MATCHES|ERROR)$")
    draft: MatchingDraft
    question: str | None = None
    matches: tuple[MatchItem, ...] = ()
    error_code: str | None = None


def deterministic_rank(listings: tuple[SearchListing, ...], requirements: tuple[RentalRequirement, ...]) -> tuple[MatchItem, ...]:
    hard = {item.name: item for item in requirements if item.kind == "HARD"}
    soft = {item.name: item for item in requirements if item.kind == "SOFT"}
    ranked: list[tuple[int, SearchListing, tuple[str, ...]]] = []
    for listing in listings:
        if listing.screening.overall_hard_outcome not in {"HARD_PASS", "NO_HARD_CRITERIA"}:
            continue
        reasons: list[str] = ["satisfies all hard constraints"] if hard else []
        score = 70 if hard else 50
        if "furnished_status" in soft and listing.furnished_status == soft["furnished_status"].value:
            score += 20; reasons.append("furnishing preference satisfied")
        if "target_rent_sgd" in soft and listing.monthly_rent_sgd is not None:
            target = Decimal(str(soft["target_rent_sgd"].value))
            score += max(0, 10 - min(10, int(abs(listing.monthly_rent_sgd - target) / Decimal(100))))
            reasons.append("close to target budget")
        if listing.monthly_rent_sgd is not None:
            reasons.append(f"S${listing.monthly_rent_sgd}/month")
        ranked.append((score, listing, tuple(reasons)))
    ranked.sort(key=lambda item: (-item[0], item[1].monthly_rent_sgd is None, item[1].monthly_rent_sgd or Decimal(0), str(item[1].listing_id)))
    return tuple(MatchItem(rank=index, listing_id=item[1].listing_id, title=item[1].title, monthly_rent_sgd=item[1].monthly_rent_sgd, bedrooms=item[1].bedrooms, bathrooms=item[1].bathrooms, furnished_status=item[1].furnished_status, match_score=min(100, item[0]), reasons=item[2]) for index, item in enumerate(ranked[:10], 1))

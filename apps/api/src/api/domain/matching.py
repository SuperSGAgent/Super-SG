from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from api.domain.requirements import RequirementState, SearchIntent
from api.domain.search import SearchListing


class MatchingModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MatchingTurnRequest(MatchingModel):
    conversation_id: str = Field(min_length=1, max_length=128)
    turn_revision: int = Field(ge=1)
    message: str = Field(min_length=1, max_length=4000)
    state: RequirementState | None = None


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
    state: RequirementState
    intent: SearchIntent | None = None
    question: str | None = None
    matches: tuple[MatchItem, ...] = ()
    error_code: str | None = None


def deterministic_rank(listings: tuple[SearchListing, ...], intent: SearchIntent) -> tuple[MatchItem, ...]:
    soft = {item.criterion.value: item for item in intent.soft_preferences}
    ranked: list[tuple[int, SearchListing, tuple[str, ...]]] = []
    for listing in listings:
        if listing.screening.overall_hard_outcome not in {"HARD_PASS", "NO_HARD_CRITERIA"}:
            continue
        reasons = ["satisfies all hard constraints"] if intent.hard_constraints else []
        score = 70 if intent.hard_constraints else 50
        location = soft.get("target_location")
        if location and listing.property_address and str(location.value).casefold() in listing.property_address.casefold():
            score += 20
            reasons.append("location preference satisfied")
        furnishing = soft.get("furnished_status")
        if furnishing and listing.furnished_status == furnishing.value:
            score += 20
            reasons.append("furnishing preference satisfied")
        target = soft.get("monthly_rent_sgd")
        if target and listing.monthly_rent_sgd is not None:
            desired = getattr(target.value, "minimum", None) or getattr(target.value, "maximum", None)
            if desired is not None:
                score += max(0, 10 - min(10, int(abs(listing.monthly_rent_sgd - desired) / Decimal(100))))
                reasons.append("close to target budget")
        if listing.monthly_rent_sgd is not None:
            reasons.append(f"S${listing.monthly_rent_sgd}/month")
        ranked.append((score, listing, tuple(reasons)))
    ranked.sort(key=lambda item: (-item[0], item[1].monthly_rent_sgd is None, item[1].monthly_rent_sgd or Decimal(0), str(item[1].listing_id)))
    return tuple(MatchItem(rank=index, listing_id=item[1].listing_id, title=item[1].title, monthly_rent_sgd=item[1].monthly_rent_sgd, bedrooms=item[1].bedrooms, bathrooms=item[1].bathrooms, furnished_status=item[1].furnished_status, match_score=min(100, item[0]), reasons=item[2]) for index, item in enumerate(ranked[:10], 1))

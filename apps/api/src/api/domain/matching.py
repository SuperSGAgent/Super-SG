from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from api.domain.requirements import (
    CriterionType,
    DateWindow,
    NumericRange,
    RequirementState,
    SearchIntent,
)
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


def _within(value: Decimal | int | None, bounds: NumericRange) -> bool:
    if value is None:
        return False
    parsed = Decimal(str(value))
    if bounds.minimum is not None and (
        parsed < bounds.minimum
        or (parsed == bounds.minimum and not bounds.minimum_inclusive)
    ):
        return False
    return not (
        bounds.maximum is not None
        and (parsed > bounds.maximum or (parsed == bounds.maximum and not bounds.maximum_inclusive))
    )


def _date_within(value: date | None, bounds: DateWindow) -> bool:
    if value is None:
        return False
    if bounds.earliest is not None and (
        value < bounds.earliest
        or (value == bounds.earliest and not bounds.earliest_inclusive)
    ):
        return False
    return not (
        bounds.latest is not None
        and (value > bounds.latest or (value == bounds.latest and not bounds.latest_inclusive))
    )


def hard_constraint_evidence(
    listing: SearchListing, intent: SearchIntent
) -> tuple[str, ...] | None:
    """Return the exact hard evidence, or None when any hard constraint fails.

    This is deliberately stricter than a screening summary: every confirmed hard
    requirement must be evaluated here before a listing can be ranked.
    """
    evidence: list[str] = []
    for item in intent.hard_constraints:
        criterion = item.criterion
        value = item.value
        if criterion == CriterionType.MONTHLY_RENT_SGD and isinstance(value, NumericRange):
            passed = _within(listing.monthly_rent_sgd, value)
            label = "maximum rent" if value.maximum is not None else "target rent"
        elif criterion == CriterionType.BEDROOMS and isinstance(value, NumericRange):
            passed = _within(listing.bedrooms, value)
            label = "minimum bedrooms"
        elif criterion == CriterionType.BATHROOMS and isinstance(value, NumericRange):
            passed = _within(listing.bathrooms, value)
            label = "minimum bathrooms"
        elif criterion == CriterionType.FLOOR_AREA_SQFT and isinstance(value, NumericRange):
            passed = _within(listing.floor_area_sqft, value)
            label = "minimum floor area"
        elif criterion == CriterionType.MOVE_IN_TIMING and isinstance(value, DateWindow):
            passed = _date_within(listing.availability_date, value)
            label = "move-in timing"
        elif criterion == CriterionType.FURNISHING_STATUS:
            passed = listing.furnished_status == value
            label = "furnishing status"
        elif criterion == CriterionType.TARGET_LOCATION:
            passed = bool(
                listing.property_address
                and str(value).casefold() in listing.property_address.casefold()
            )
            label = "location"
        else:
            # Commute/transit evidence is not stored in the listing domain. A
            # hard claim therefore fails closed instead of silently passing.
            passed = False
            label = criterion.value
        if not passed:
            return None
        evidence.append(f"satisfies hard {label}")
    return tuple(evidence)


def deterministic_rank(listings: tuple[SearchListing, ...], intent: SearchIntent) -> tuple[MatchItem, ...]:
    soft = {item.criterion.value: item for item in intent.soft_preferences}
    ranked: list[tuple[int, SearchListing, tuple[str, ...]]] = []
    for listing in listings:
        if listing.screening.overall_hard_outcome not in {"HARD_PASS", "NO_HARD_CRITERIA"}:
            continue
        hard_evidence = hard_constraint_evidence(listing, intent)
        if hard_evidence is None:
            continue
        reasons = list(hard_evidence)
        score = 70 if intent.hard_constraints else 50
        location = soft.get("target_location")
        if location and listing.property_address and str(location.value).casefold() in listing.property_address.casefold():
            score += 20
            reasons.append("soft location preference matched")
        furnishing = soft.get("furnished_status")
        if furnishing and listing.furnished_status == furnishing.value:
            score += 20
            reasons.append("soft furnishing preference matched")
        target = soft.get("monthly_rent_sgd")
        if target and listing.monthly_rent_sgd is not None:
            desired = getattr(target.value, "minimum", None) or getattr(target.value, "maximum", None)
            if desired is not None:
                score += max(0, 10 - min(10, int(abs(listing.monthly_rent_sgd - desired) / Decimal(100))))
                reasons.append("soft target budget matched")
        if listing.monthly_rent_sgd is not None:
            reasons.append(f"S${listing.monthly_rent_sgd}/month")
        ranked.append((score, listing, tuple(reasons)))
    ranked.sort(key=lambda item: (-item[0], item[1].monthly_rent_sgd is None, item[1].monthly_rent_sgd or Decimal(0), str(item[1].listing_id)))
    return tuple(MatchItem(rank=index, listing_id=item[1].listing_id, title=item[1].title, monthly_rent_sgd=item[1].monthly_rent_sgd, bedrooms=item[1].bedrooms, bathrooms=item[1].bathrooms, furnished_status=item[1].furnished_status, match_score=min(100, item[0]), reasons=item[2]) for index, item in enumerate(ranked[:10], 1))

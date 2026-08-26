from __future__ import annotations

from sqlalchemy.orm import Session

from api.domain.matching import (
    MatchingDraft,
    MatchingTurnRequest,
    MatchingTurnResponse,
    RentalRequirement,
    deterministic_rank,
)
from api.domain.screening import CriterionKind, CriterionType, ScreeningCriterion
from api.domain.search import ListingSearchRequest
from api.providers.requirements import RequirementProvider
from api.services.search import search_listings


def _criteria(requirements: tuple[RentalRequirement, ...]) -> tuple[ScreeningCriterion, ...]:
    mapped = {"max_rent_sgd": CriterionType.MAX_MONTHLY_RENT_SGD, "bedrooms": CriterionType.MIN_BEDROOMS, "bathrooms": CriterionType.MIN_BATHROOMS, "min_floor_area_sqft": CriterionType.MIN_FLOOR_AREA_SQFT, "furnished_status": CriterionType.ACCEPTED_FURNISHED_STATUSES}
    result = []
    for index, item in enumerate(requirements):
        criterion_type = mapped.get(item.name)
        if criterion_type is None or item.kind != "HARD":
            continue
        target = item.value
        if item.name == "max_rent_sgd": target = target.get("maximum", target) if isinstance(target, dict) else target
        if item.name == "furnished_status": target = [target]
        result.append(ScreeningCriterion(criterion_id=f"matching-{index}", kind=CriterionKind.HARD, type=criterion_type, target=target))
    return tuple(result)


def process_matching_turn(session: Session, request: MatchingTurnRequest, provider: RequirementProvider) -> MatchingTurnResponse:
    prior = request.draft or MatchingDraft(conversation_id=request.conversation_id)
    if prior.conversation_id != request.conversation_id or request.turn_revision <= prior.revision:
        raise ValueError("stale matching draft revision")
    extracted = provider.extract(request.message)
    by_name = {item.name: item for item in prior.requirements}
    for item in extracted:
        previous = by_name.get(item.name)
        if previous is not None and previous.value != item.value and previous.kind == "HARD":
            return MatchingTurnResponse(action="FOLLOW_UP", draft=prior, question=f"You gave two different hard values for {item.name}. Which one should I use?")
        by_name[item.name] = item
    draft = MatchingDraft(conversation_id=request.conversation_id, revision=prior.revision + 1, requirements=tuple(by_name.values()))
    required = {item.name for item in draft.requirements}
    if "max_rent_sgd" not in required and "target_rent_sgd" not in required:
        return MatchingTurnResponse(action="FOLLOW_UP", draft=draft, question="What is your maximum monthly rent in SGD?")
    if "target_location" not in required:
        return MatchingTurnResponse(action="FOLLOW_UP", draft=draft, question="Which Singapore area or neighbourhood should I search?")
    result = search_listings(session, ListingSearchRequest(criteria=_criteria(draft.requirements), limit=50))
    location = next((item.value for item in draft.requirements if item.name == "target_location"), None)
    listings = tuple(item for item in result.listings if not location or (item.property_address and str(location).casefold() in item.property_address.casefold()) or (item.title and str(location).casefold() in item.title.casefold()))
    matches = deterministic_rank(listings, draft.requirements)
    return MatchingTurnResponse(action="MATCHES" if matches else "NO_MATCHES", draft=draft, matches=matches)

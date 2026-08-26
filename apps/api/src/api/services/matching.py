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
    mapped = {"max_rent_sgd": CriterionType.MAX_MONTHLY_RENT_SGD, "bedrooms": CriterionType.MIN_BEDROOMS, "bathrooms": CriterionType.MIN_BATHROOMS, "min_floor_area_sqft": CriterionType.MIN_FLOOR_AREA_SQFT}
    result = []
    for index, item in enumerate(requirements):
        criterion_type = mapped.get(item.name)
        if criterion_type is None or item.kind != "HARD":
            continue
        target = item.value
        if item.name == "max_rent_sgd": target = target.get("maximum", target) if isinstance(target, dict) else target
        result.append(ScreeningCriterion(criterion_id=f"matching-{index}", kind=CriterionKind.HARD, type=criterion_type, target=target))
    return tuple(result)


def process_matching_turn(session: Session, request: MatchingTurnRequest, provider: RequirementProvider) -> MatchingTurnResponse:
    prior = request.draft or MatchingDraft(conversation_id=request.conversation_id)
    if prior.conversation_id != request.conversation_id or request.turn_revision <= prior.revision:
        raise ValueError("stale matching draft revision")
    extracted = provider.extract(request.message)
    by_name = {item.name: item for item in prior.requirements}
    by_name.update({item.name: item for item in extracted})
    draft = MatchingDraft(conversation_id=request.conversation_id, revision=prior.revision + 1, requirements=tuple(by_name.values()))
    required = {item.name for item in draft.requirements}
    if "max_rent_sgd" not in required and "target_rent_sgd" not in required:
        return MatchingTurnResponse(action="FOLLOW_UP", draft=draft, question="What is your maximum monthly rent in SGD?")
    if "target_location" not in required:
        return MatchingTurnResponse(action="FOLLOW_UP", draft=draft, question="Which Singapore area or neighbourhood should I search?")
    result = search_listings(session, ListingSearchRequest(criteria=_criteria(draft.requirements), limit=50))
    matches = deterministic_rank(result.listings, draft.requirements)
    return MatchingTurnResponse(action="MATCHES" if matches else "NO_MATCHES", draft=draft, matches=matches)

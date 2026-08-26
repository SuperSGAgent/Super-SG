from __future__ import annotations

from sqlalchemy.orm import Session

from api.domain.matching import (
    MatchingTurnRequest,
    MatchingTurnResponse,
    deterministic_rank,
)
from api.domain.requirements import (
    CriterionType,
    NumericRange,
    RequirementState,
    RequirementTurn,
    SearchIntent,
    initial_requirement_state,
)
from api.domain.screening import CriterionKind, ScreeningCriterion
from api.domain.screening import CriterionType as ScreeningType
from api.domain.search import ListingSearchRequest
from api.providers.requirements import RequirementProvider
from api.services.requirements import RequirementTransitionError, apply_requirement_turn
from api.services.search import search_listings


def _state_for(request: MatchingTurnRequest) -> RequirementState:
    state = request.state or initial_requirement_state(request.conversation_id)
    if state.conversation_id != request.conversation_id:
        raise RequirementTransitionError("conversation identity does not match prior state")
    return state


def _criteria(intent: SearchIntent) -> tuple[ScreeningCriterion, ...]:
    mapped = {CriterionType.MONTHLY_RENT_SGD: ScreeningType.MAX_MONTHLY_RENT_SGD, CriterionType.BEDROOMS: ScreeningType.MIN_BEDROOMS, CriterionType.BATHROOMS: ScreeningType.MIN_BATHROOMS, CriterionType.FLOOR_AREA_SQFT: ScreeningType.MIN_FLOOR_AREA_SQFT, CriterionType.MOVE_IN_TIMING: ScreeningType.LATEST_AVAILABILITY_DATE, CriterionType.FURNISHING_STATUS: ScreeningType.ACCEPTED_FURNISHED_STATUSES}
    result: list[ScreeningCriterion] = []
    for index, item in enumerate(intent.hard_constraints):
        kind = mapped.get(item.criterion)
        if kind is None:
            continue
        value = item.value
        if isinstance(value, NumericRange):
            value = value.maximum if kind == ScreeningType.MAX_MONTHLY_RENT_SGD else value.minimum
        elif item.criterion == CriterionType.FURNISHING_STATUS:
            value = [value]
        elif hasattr(value, "latest"):
            value = value.latest
        if value is not None:
            result.append(ScreeningCriterion(criterion_id=f"matching-{index}", kind=CriterionKind.HARD, type=kind, target=value))
    return tuple(result)


def process_matching_turn(session: Session, request: MatchingTurnRequest, provider: RequirementProvider) -> MatchingTurnResponse:
    prior = _state_for(request)
    turn_id = f"turn-{request.turn_revision}"
    turn = RequirementTurn(conversation_id=request.conversation_id, turn_id=turn_id, turn_revision=request.turn_revision, prior_state_revision=prior.state_revision, user_text=request.message)
    envelope = provider.extract(request.message, turn_id, request.turn_revision)
    transition = apply_requirement_turn(prior, turn, envelope)
    state = transition.state
    if transition.search_intent is None:
        return MatchingTurnResponse(action="FOLLOW_UP", state=state, question=transition.next_question)
    intent = transition.search_intent
    result = search_listings(session, ListingSearchRequest(criteria=_criteria(intent), limit=50))
    location = next((item.value for item in intent.hard_constraints + intent.soft_preferences if item.criterion == CriterionType.TARGET_LOCATION), None)
    listings = tuple(item for item in result.listings if not location or (item.property_address and str(location).casefold() in item.property_address.casefold()) or (item.title and str(location).casefold() in item.title.casefold()))
    matches = deterministic_rank(listings, intent)
    return MatchingTurnResponse(action="MATCHES" if matches else "NO_MATCHES", state=state, intent=intent, matches=matches)

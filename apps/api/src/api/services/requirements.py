from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from api.domain.requirements import (
    CriterionEntry,
    CriterionHistory,
    CriterionType,
    IntentCriterion,
    LLMProposalEnvelope,
    NumericRange,
    ProductStatus,
    ProposalAction,
    RequirementKind,
    RequirementState,
    RequirementTurn,
    SearchIntent,
    TransitionResult,
    ValueStatus,
)

QUESTION_PRIORITY = (
    CriterionType.MONTHLY_RENT_SGD,
    CriterionType.TARGET_LOCATION,
    CriterionType.COMMUTE_ANCHOR,
    CriterionType.MOVE_IN_TIMING,
    CriterionType.BEDROOMS,
    CriterionType.BATHROOMS,
    CriterionType.FLOOR_AREA_SQFT,
    CriterionType.TRANSIT_PREFERENCE,
    CriterionType.FURNISHING_STATUS,
)
QUESTIONS = {
    CriterionType.MONTHLY_RENT_SGD: "What is your maximum monthly rent in SGD, and is that a firm limit?",
    CriterionType.TARGET_LOCATION: "Which Singapore area or neighbourhood should the search target?",
    CriterionType.COMMUTE_ANCHOR: "What specific address or area should your commute be measured to?",
    CriterionType.MOVE_IN_TIMING: "What move-in date or date window should be used?",
    CriterionType.BEDROOMS: "How many bedrooms do you need?",
    CriterionType.BATHROOMS: "How many bathrooms do you need?",
    CriterionType.FLOOR_AREA_SQFT: "Do you have a minimum floor area in square feet?",
    CriterionType.TRANSIT_PREFERENCE: "What MRT or transit access do you prefer?",
    CriterionType.FURNISHING_STATUS: "Do you require a furnished, partially furnished, or unfurnished home?",
}


class RequirementTransitionError(ValueError):
    """A bounded fail-closed transition error; the caller's prior state is unchanged."""


def _entry_map(state: RequirementState) -> dict[CriterionType, CriterionEntry]:
    return {entry.criterion: entry for entry in state.criteria}


def _history(entry: CriterionEntry) -> tuple[CriterionHistory, ...]:
    if entry.status == ValueStatus.UNKNOWN:
        return entry.history
    previous = CriterionHistory(
        value=entry.value,
        status=entry.status,
        kind=entry.kind,
        source_turn_id=entry.source_turn_id,
        source_turn_revision=entry.source_turn_revision,
        source_state_revision=entry.source_state_revision,
        explanation=entry.explanation,
    )
    return entry.history + (previous,)


def _merge_entry(
    old: CriterionEntry, proposal: Any, next_revision: int
) -> CriterionEntry:
    if old.status == ValueStatus.UNKNOWN:
        if proposal.action != ProposalAction.SET:
            raise RequirementTransitionError("cannot supersede or resolve an unknown criterion")
        status = proposal.status
        history = old.history
    elif proposal.action in {ProposalAction.SUPERSEDE, ProposalAction.RESOLVE}:
        if proposal.status != ValueStatus.CONFIRMED:
            raise RequirementTransitionError("a revision must be confirmed")
        status = ValueStatus.CONFIRMED
        history = _history(old)
    elif old.value == proposal.value and old.kind == proposal.kind:
        status = proposal.status
        history = old.history
    else:
        # Conflicting advisory extraction remains visible. It cannot silently replace
        # an active requirement without an explicit supersede/resolve action.
        status = ValueStatus.CONTRADICTORY
        history = _history(old)
    return CriterionEntry(
        criterion=old.criterion,
        value=proposal.value,
        status=status,
        kind=proposal.kind,
        source_turn_id=proposal.source_turn_id,
        source_turn_revision=proposal.source_turn_revision,
        source_state_revision=next_revision,
        explanation=proposal.explanation,
        history=history,
    )


def _readiness(
    entries: dict[CriterionType, CriterionEntry], *, require_move_in: bool
) -> tuple[ProductStatus, tuple[CriterionType, ...], str]:
    rent = entries[CriterionType.MONTHLY_RENT_SGD]
    rent_value = rent.value if isinstance(rent.value, NumericRange) else None
    rent_ready = (
        rent.status == ValueStatus.CONFIRMED
        and rent.kind == RequirementKind.HARD
        and rent_value is not None
        and rent_value.maximum is not None
    )
    target = entries[CriterionType.TARGET_LOCATION]
    anchor = entries[CriterionType.COMMUTE_ANCHOR]
    location_ready = any(
        item.status == ValueStatus.CONFIRMED for item in (target, anchor)
    )
    move_in = entries[CriterionType.MOVE_IN_TIMING]
    move_in_ready = move_in.status == ValueStatus.CONFIRMED

    unresolved: list[CriterionType] = []
    for criterion, entry in entries.items():
        if entry.status in {ValueStatus.AMBIGUOUS, ValueStatus.CONTRADICTORY}:
            unresolved.append(criterion)
    if not rent_ready and CriterionType.MONTHLY_RENT_SGD not in unresolved:
        unresolved.append(CriterionType.MONTHLY_RENT_SGD)
    if not location_ready:
        if CriterionType.TARGET_LOCATION not in unresolved:
            unresolved.append(CriterionType.TARGET_LOCATION)
        if CriterionType.COMMUTE_ANCHOR not in unresolved:
            unresolved.append(CriterionType.COMMUTE_ANCHOR)
    if require_move_in and not move_in_ready and CriterionType.MOVE_IN_TIMING not in unresolved:
        unresolved.append(CriterionType.MOVE_IN_TIMING)
    unresolved.sort(key=QUESTION_PRIORITY.index)
    ready = rent_ready and location_ready and (move_in_ready or not require_move_in)
    if ready:
        return ProductStatus.READY, tuple(unresolved), "Minimum useful search inputs are validated."
    return (
        ProductStatus.COLLECTING,
        tuple(unresolved),
        "A usable hard maximum rent and either a target location or commute anchor are required"
        + (", along with confirmed move-in timing." if require_move_in else "."),
    )


def _intent(state: RequirementState) -> SearchIntent:
    if state.status != ProductStatus.READY:
        raise RequirementTransitionError("SearchIntent may only be built from a READY state")
    hard: list[IntentCriterion] = []
    soft: list[IntentCriterion] = []
    for entry in state.criteria:
        if entry.status != ValueStatus.CONFIRMED or entry.kind == RequirementKind.UNSPECIFIED:
            continue
        item = IntentCriterion(
            criterion=entry.criterion,
            value=entry.value,
            source_turn_id=entry.source_turn_id,
            source_turn_revision=entry.source_turn_revision,
            source_state_revision=entry.source_state_revision,
            explanation=entry.explanation,
        )
        (hard if entry.kind == RequirementKind.HARD else soft).append(item)
    return SearchIntent(
        conversation_id=state.conversation_id,
        state_revision=state.state_revision,
        hard_constraints=tuple(hard),
        soft_preferences=tuple(soft),
        unresolved_information=state.unresolved_fields,
        rule_set_version=state.rule_set_version,
    )


def apply_requirement_turn(
    prior_state: RequirementState,
    turn: RequirementTurn,
    envelope: LLMProposalEnvelope | dict[str, Any] | str,
    *,
    require_move_in: bool = False,
) -> TransitionResult:
    """Apply one validated advisory envelope as one atomic, deterministic transition."""
    if turn.conversation_id != prior_state.conversation_id:
        raise RequirementTransitionError("conversation identity does not match prior state")
    if turn.prior_state_revision != prior_state.state_revision:
        raise RequirementTransitionError("stale prior state revision")
    if turn.turn_revision <= prior_state.last_turn_revision:
        raise RequirementTransitionError("stale or replayed turn revision")
    if turn.turn_id in prior_state.accepted_turn_ids:
        raise RequirementTransitionError("duplicate turn ID")
    try:
        proposal = (
            LLMProposalEnvelope.model_validate_json(envelope)
            if isinstance(envelope, str)
            else LLMProposalEnvelope.model_validate(envelope)
        )
    except (ValidationError, ValueError, TypeError) as error:
        raise RequirementTransitionError("invalid LLM proposal envelope") from error
    if (proposal.turn_id, proposal.turn_revision) != (
        turn.turn_id,
        turn.turn_revision,
    ):
        raise RequirementTransitionError("LLM envelope does not match accepted turn")

    next_revision = prior_state.state_revision + 1
    entries = _entry_map(prior_state)
    for item in proposal.proposals:
        entries[item.criterion] = _merge_entry(entries[item.criterion], item, next_revision)
    status, unresolved, explanation = _readiness(entries, require_move_in=require_move_in)
    state = RequirementState(
        conversation_id=prior_state.conversation_id,
        state_revision=next_revision,
        last_turn_revision=turn.turn_revision,
        accepted_turn_ids=prior_state.accepted_turn_ids + (turn.turn_id,),
        criteria=tuple(entries[criterion] for criterion in CriterionType),
        unsupported_claims=prior_state.unsupported_claims + proposal.unsupported_claims,
        status=status,
        unresolved_fields=unresolved,
        readiness_explanation=explanation,
        rule_set_version=prior_state.rule_set_version,
    )
    if status == ProductStatus.READY:
        return TransitionResult(state=state, search_intent=_intent(state))
    question_field = next(
        criterion for criterion in QUESTION_PRIORITY if criterion in unresolved
    )
    return TransitionResult(state=state, next_question=QUESTIONS[question_field])


transition_requirements = apply_requirement_turn
build_search_intent = _intent

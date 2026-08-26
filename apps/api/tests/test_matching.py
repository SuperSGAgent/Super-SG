from decimal import Decimal
from uuid import uuid4

from api.domain.matching import MatchItem
from api.domain.requirements import (
    CriterionType,
    NumericRange,
    RequirementKind,
    ValueStatus,
    initial_requirement_state,
)
from api.services.requirements import RequirementTransitionError, apply_requirement_turn


def _apply(state, revision, *proposals):
    from api.domain.requirements import (
        LLMProposalEnvelope,
        ProposedCriterion,
        RequirementTurn,
    )

    turn_id = f"turn-{revision}"
    envelope = LLMProposalEnvelope(
        turn_id=turn_id,
        turn_revision=revision,
        proposals=tuple(
            ProposedCriterion(
                criterion=criterion,
                value=value,
                status=ValueStatus.CONFIRMED,
                kind=kind,
                source_turn_id=turn_id,
                source_turn_revision=revision,
                explanation="explicit user requirement",
            )
            for criterion, value, kind in proposals
        ),
    )
    turn = RequirementTurn(
        conversation_id=state.conversation_id,
        turn_id=turn_id,
        turn_revision=revision,
        prior_state_revision=state.state_revision,
        user_text="test",
    )
    return apply_requirement_turn(state, turn, envelope)


def test_matching_uses_canonical_requirement_state_surface():
    state = initial_requirement_state("conversation-1")
    assert state.criteria[0].criterion == CriterionType.MONTHLY_RENT_SGD
    assert state.criteria[0].status == ValueStatus.UNKNOWN
    assert RequirementKind.HARD.value == "HARD"
    assert NumericRange(maximum=3200).maximum == 3200


def test_match_item_is_bounded():
    item = MatchItem(rank=1, listing_id=uuid4(), title="A", monthly_rent_sgd=Decimal(3000), bedrooms=2, bathrooms=1, furnished_status="furnished", match_score=90, reasons=("stored fact",))
    assert item.match_score == 90


def test_matching_reuses_state_machine_and_preserves_hard_soft_across_turns():
    state = initial_requirement_state("conversation-1")
    first = _apply(
        state,
        1,
        (CriterionType.MONTHLY_RENT_SGD, NumericRange(maximum=3200), RequirementKind.HARD),
        (CriterionType.BEDROOMS, NumericRange(minimum=2), RequirementKind.HARD),
        (CriterionType.TARGET_LOCATION, "Tampines", RequirementKind.SOFT),
    )
    assert first.search_intent is not None
    second = _apply(
        first.state,
        2,
        (CriterionType.COMMUTE_ANCHOR, "Marina Bay", RequirementKind.HARD),
        (CriterionType.TRANSIT_PREFERENCE, "near MRT", RequirementKind.SOFT),
    )
    assert second.search_intent is not None
    assert {item.criterion for item in second.search_intent.hard_constraints} == {
        CriterionType.MONTHLY_RENT_SGD,
        CriterionType.BEDROOMS,
        CriterionType.COMMUTE_ANCHOR,
    }
    assert {item.criterion for item in second.search_intent.soft_preferences} == {
        CriterionType.TARGET_LOCATION,
        CriterionType.TRANSIT_PREFERENCE,
    }
    assert second.state.accepted_turn_ids == ("turn-1", "turn-2")


def test_matching_conflicting_correction_does_not_silently_overwrite_state():
    state = initial_requirement_state("conversation-2")
    first = _apply(
        state,
        1,
        (CriterionType.MONTHLY_RENT_SGD, NumericRange(maximum=3200), RequirementKind.HARD),
        (CriterionType.TARGET_LOCATION, "Tampines", RequirementKind.HARD),
    )
    conflicting = _apply(
        first.state,
        2,
        (CriterionType.MONTHLY_RENT_SGD, NumericRange(maximum=3500), RequirementKind.HARD),
    )
    rent = conflicting.state.criteria[0]
    assert rent.status == ValueStatus.CONTRADICTORY
    assert len(rent.history) == 1
    assert conflicting.search_intent is None


def test_matching_rejects_malformed_or_stale_transition_without_state_divergence():
    state = initial_requirement_state("conversation-3")
    try:
        _apply(state, 1, (CriterionType.MONTHLY_RENT_SGD, {"maximum": -1}, RequirementKind.HARD))
    except (RequirementTransitionError, ValueError):
        pass
    else:
        raise AssertionError("malformed provider proposal must fail closed")
    first = _apply(
        state,
        1,
        (CriterionType.MONTHLY_RENT_SGD, NumericRange(maximum=3200), RequirementKind.HARD),
    )
    try:
        _apply(first.state, 1, (CriterionType.TARGET_LOCATION, "Tampines", RequirementKind.HARD))
    except RequirementTransitionError:
        pass
    else:
        raise AssertionError("replayed turn must fail closed")
    assert first.state.state_revision == 1
    assert first.state.last_turn_revision == 1

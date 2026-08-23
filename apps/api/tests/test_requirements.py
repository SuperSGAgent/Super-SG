from copy import deepcopy

import pytest
from pydantic import ValidationError

from api.domain.requirements import (
    CriterionType,
    LLMProposalEnvelope,
    ProductStatus,
    ProposalAction,
    ProposedCriterion,
    RequirementKind,
    RequirementTurn,
    UnsupportedClaim,
    ValueStatus,
    initial_requirement_state,
)
from api.services.requirements import RequirementTransitionError, apply_requirement_turn


def proposal(
    turn_id: str,
    revision: int,
    criterion: CriterionType,
    value: object,
    *,
    kind: RequirementKind = RequirementKind.UNSPECIFIED,
    status: ValueStatus = ValueStatus.CONFIRMED,
    action: ProposalAction = ProposalAction.SET,
) -> ProposedCriterion:
    return ProposedCriterion(
        criterion=criterion,
        value=value,
        status=status,
        kind=kind,
        action=action,
        source_turn_id=turn_id,
        source_turn_revision=revision,
        explanation=f"Explicit {criterion.value} statement.",
    )


def transition(state, turn_id, revision, proposals=(), unsupported=()):
    return apply_requirement_turn(
        state,
        RequirementTurn(
            conversation_id=state.conversation_id,
            turn_id=turn_id,
            turn_revision=revision,
            prior_state_revision=state.state_revision,
        ),
        LLMProposalEnvelope(
            turn_id=turn_id,
            turn_revision=revision,
            proposals=proposals,
            unsupported_claims=unsupported,
        ),
    )


def test_unknown_closed_surface_and_sparse_request_choose_budget_first():
    state = initial_requirement_state("opaque-session")
    assert [item.criterion for item in state.criteria] == list(CriterionType)
    assert all(item.status == ValueStatus.UNKNOWN for item in state.criteria)

    result = transition(
        state,
        "turn-1",
        1,
        (
            proposal("turn-1", 1, CriterionType.BEDROOMS, {"minimum": 2}),
            proposal(
                "turn-1",
                1,
                CriterionType.TARGET_LOCATION,
                "near my office",
                status=ValueStatus.AMBIGUOUS,
            ),
        ),
    )
    assert result.state.status == ProductStatus.COLLECTING
    assert result.next_question.startswith("What is your maximum monthly rent")
    assert result.search_intent is None


def test_hard_soft_and_minimum_readiness_emit_boundary_only():
    state = initial_requirement_state("session-a")
    result = transition(
        state,
        "t1",
        1,
        (
            proposal(
                "t1",
                1,
                CriterionType.MONTHLY_RENT_SGD,
                {"maximum": "3500.00"},
                kind=RequirementKind.HARD,
            ),
            proposal(
                "t1",
                1,
                CriterionType.COMMUTE_ANCHOR,
                "Raffles Place MRT",
                kind=RequirementKind.HARD,
            ),
            proposal(
                "t1",
                1,
                CriterionType.TRANSIT_PREFERENCE,
                "prefer MRT access",
                kind=RequirementKind.SOFT,
            ),
        ),
    )
    assert result.state.status == ProductStatus.READY
    assert result.next_question is None
    assert [item.criterion for item in result.search_intent.hard_constraints] == [
        CriterionType.MONTHLY_RENT_SGD,
        CriterionType.COMMUTE_ANCHOR,
    ]
    assert result.search_intent.soft_preferences[0].criterion == CriterionType.TRANSIT_PREFERENCE
    assert not hasattr(result.search_intent, "listing_ids")


def test_conflict_visible_then_explicit_revision_preserves_history():
    state = transition(
        initial_requirement_state("session-b"),
        "t1",
        1,
        (
            proposal(
                "t1", 1, CriterionType.MONTHLY_RENT_SGD,
                {"maximum": 3000}, kind=RequirementKind.HARD,
            ),
        ),
    ).state
    conflict = transition(
        state,
        "t2",
        2,
        (
            proposal(
                "t2", 2, CriterionType.MONTHLY_RENT_SGD,
                {"minimum": 3500}, kind=RequirementKind.HARD,
            ),
        ),
    )
    rent = conflict.state.criteria[0]
    assert rent.status == ValueStatus.CONTRADICTORY
    assert rent.history[0].value.maximum == 3000
    assert conflict.search_intent is None

    revised = transition(
        conflict.state,
        "t3",
        3,
        (
            proposal(
                "t3", 3, CriterionType.MONTHLY_RENT_SGD,
                {"maximum": 3800}, kind=RequirementKind.HARD,
                action=ProposalAction.RESOLVE,
            ),
        ),
    )
    rent = revised.state.criteria[0]
    assert rent.status == ValueStatus.CONFIRMED
    assert [item.source_turn_id for item in rent.history] == ["t1", "t2"]


def test_unsupported_is_separate_and_schema_rejects_unsupported_criterion():
    state = initial_requirement_state("session-c")
    result = transition(
        state,
        "t1",
        1,
        unsupported=(UnsupportedClaim(
            name="pet_policy", source_turn_id="t1", source_turn_revision=1,
            explanation="User asked about pets."
        ),),
    )
    assert result.state.unsupported_claims[0].name == "pet_policy"
    with pytest.raises(ValidationError):
        ProposedCriterion(
            criterion="pet_policy",
            value=True,
            status="CONFIRMED",
            source_turn_id="t2",
            source_turn_revision=2,
            explanation="pets",
        )


def test_invalid_envelope_stale_and_replay_fail_without_mutation():
    state = initial_requirement_state("session-d")
    original = deepcopy(state)
    turn = RequirementTurn(
        conversation_id="session-d", turn_id="t1", turn_revision=1, prior_state_revision=0
    )
    with pytest.raises(RequirementTransitionError, match="invalid LLM"):
        apply_requirement_turn(state, turn, "not-json")
    assert state == original

    accepted = apply_requirement_turn(
        state, turn, LLMProposalEnvelope(turn_id="t1", turn_revision=1)
    ).state
    with pytest.raises(RequirementTransitionError, match="stale prior"):
        apply_requirement_turn(accepted, turn, LLMProposalEnvelope(turn_id="t1", turn_revision=1))


def test_exact_numeric_boundaries_and_ambiguous_move_in():
    exact = proposal(
        "t1", 1, CriterionType.MONTHLY_RENT_SGD,
        {"minimum": 3500, "maximum": 3500}, kind=RequirementKind.HARD,
    )
    assert exact.value.minimum == exact.value.maximum
    with pytest.raises(ValidationError):
        proposal(
            "t1", 1, CriterionType.MONTHLY_RENT_SGD,
            {"minimum": 3500, "maximum": 3500, "maximum_inclusive": False},
        )

    state = initial_requirement_state("session-e")
    result = transition(
        state,
        "t1",
        1,
        (proposal(
            "t1", 1, CriterionType.MOVE_IN_TIMING,
            {"earliest": "2026-09-01", "latest": "2026-09-30"},
            status=ValueStatus.AMBIGUOUS,
        ),),
    )
    assert CriterionType.MOVE_IN_TIMING in result.state.unresolved_fields

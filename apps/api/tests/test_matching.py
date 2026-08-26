from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from api.domain.matching import MatchItem, deterministic_rank
from api.domain.requirements import (
    CriterionType,
    DateWindow,
    IntentCriterion,
    NumericRange,
    RequirementKind,
    SearchIntent,
    ValueStatus,
    initial_requirement_state,
)
from api.domain.search import SearchListing, SearchScreening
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


def _listing(**overrides):
    values = {
        "listing_id": uuid4(), "observation_id": uuid4(), "is_active": True,
        "is_latest_observation": True, "title": "Rental", "property_address": "Tampines",
        "source_name": "test", "monthly_rent_sgd": Decimal(3000), "bedrooms": 2,
        "bathrooms": Decimal(1), "floor_area_sqft": Decimal(800),
        "furnished_status": "furnished", "availability_date": date(2026, 9, 1),
        "field_statuses": {},
        "screening": SearchScreening(
            listing_id=uuid4(), observation_id=uuid4(), rule_set_version="spec-004-v1",
            decisions=(), overall_hard_outcome="NO_HARD_CRITERIA", soft_summary={}
        ),
    }
    values.update(overrides)
    values["screening"] = SearchScreening(
        listing_id=values["listing_id"], observation_id=values["observation_id"],
        rule_set_version="spec-004-v1", decisions=(), overall_hard_outcome="NO_HARD_CRITERIA", soft_summary={}
    )
    return SearchListing(**values)


def _intent(*hard, soft=()):
    return SearchIntent(
        conversation_id="test-conversation", state_revision=1,
        hard_constraints=hard, soft_preferences=soft, unresolved_information=()
    )


def _criterion(criterion, value):
    return IntentCriterion(
        criterion=criterion, value=value, source_turn_id="turn-1",
        source_turn_revision=1, source_state_revision=1, explanation="test"
    )


@pytest.mark.parametrize(
        ("criterion", "good", "bad"),
    [
        (CriterionType.MONTHLY_RENT_SGD, NumericRange(maximum=3200), NumericRange(maximum=2800)),
        (CriterionType.BEDROOMS, NumericRange(minimum=2), NumericRange(minimum=3)),
        (CriterionType.BATHROOMS, NumericRange(minimum=1), NumericRange(minimum=2)),
        (CriterionType.FLOOR_AREA_SQFT, NumericRange(minimum=700), NumericRange(minimum=900)),
        (CriterionType.MOVE_IN_TIMING, DateWindow(latest=date(2026, 9, 15)), DateWindow(latest=date(2026, 8, 31))),
        (CriterionType.FURNISHING_STATUS, "furnished", "unfurnished"),
        (CriterionType.TARGET_LOCATION, "Tampines", "Jurong"),
    ],
)
def test_each_supported_hard_constraint_excludes_non_compliant_listing(criterion, good, bad):
    intent = _intent(
        _criterion(criterion, good)
    )
    good_listing = _listing()
    bad_listing = _listing(
        monthly_rent_sgd=Decimal(3500) if criterion == CriterionType.MONTHLY_RENT_SGD else Decimal(3000),
        bedrooms=1 if criterion == CriterionType.BEDROOMS else 2,
        bathrooms=Decimal(0) if criterion == CriterionType.BATHROOMS else Decimal(1),
        floor_area_sqft=Decimal(600) if criterion == CriterionType.FLOOR_AREA_SQFT else Decimal(800),
        availability_date=date(2026, 10, 1) if criterion == CriterionType.MOVE_IN_TIMING else date(2026, 9, 1),
        furnished_status="unfurnished" if criterion == CriterionType.FURNISHING_STATUS else "furnished",
        property_address="Jurong" if criterion == CriterionType.TARGET_LOCATION else "Tampines",
    )
    assert deterministic_rank((good_listing,), intent)
    assert deterministic_rank((bad_listing,), intent) == ()


@pytest.mark.parametrize("criterion", [CriterionType.COMMUTE_ANCHOR, CriterionType.TRANSIT_PREFERENCE])
def test_hard_constraints_without_deterministic_listing_evidence_fail_closed(criterion):
    entry = _criterion(criterion, "Marina Bay")
    assert deterministic_rank((_listing(),), _intent(entry)) == ()


def test_explanations_are_consistent_with_hard_and_soft_evidence():
    hard = _criterion(CriterionType.BEDROOMS, NumericRange(minimum=2))
    soft = _criterion(CriterionType.FURNISHING_STATUS, "furnished")
    match = deterministic_rank((_listing(),), _intent(hard, soft= (soft,)))[0]
    assert "satisfies hard minimum bedrooms" in match.reasons
    assert "soft furnishing preference matched" in match.reasons
    miss = deterministic_rank((_listing(furnished_status="unfurnished"),), _intent(hard, soft=(soft,)))[0]
    assert "soft furnishing preference matched" not in miss.reasons

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from api.domain.advisor_facts import PreferenceFact, preference_facts
from api.domain.candidate_evaluation import ListingFactEvidence, evaluate_candidate
from api.domain.preferences import (
    PreferenceClarification,
    PreferenceOperation,
    PreferencePatch,
    PreferenceState,
    apply_preference_patch,
    validate_preference_value,
)
from api.domain.preferences import (
    PreferenceField as F,
)
from api.domain.preferences import (
    PreferenceImportance as I,
)
from api.services.rental_preferences import project_constraints
from api.services.rental_search import search_request_for_preferences

NOW = datetime(2026, 10, 19, 12, tzinfo=UTC)


def patch(state, field, value, quote, importance=None, strength="hard"):
    return apply_preference_patch(
        state,
        PreferencePatch(
            base_revision=state.revision,
            operations=(
                PreferenceOperation(
                    op="set",
                    field=field,
                    value=value,
                    strength=strength,
                    source_message_id=f"t{state.revision + 1}",
                    evidence_text=quote,
                    importance=importance,
                ),
            ),
        ),
        client_message_id=f"t{state.revision + 1}",
        user_message=quote,
        proposed_profile=None,
        accepted_at=NOW,
    ).state


def fact(field, value, strength="hard"):
    return PreferenceFact(
        field=field, value=value, strength=strength, status="confirmed", task_revision=3
    )


def evidence(value, **kwargs):
    return ListingFactEvidence(
        value=value,
        status="present",
        reference="observation:field",
        revision="r7",
        observed_at=NOW - timedelta(hours=1),
        **kwargs,
    )


def evaluate(preferences, facts):
    return evaluate_candidate(
        listing_id=uuid4(),
        preferences=tuple(preferences),
        facts=facts,
        catalog_revision="catalog-r9",
        as_of=NOW,
    )


def test_importance_is_independent_and_preserved_on_value_correction():
    state = patch(
        PreferenceState(),
        F.LOCATION_AREA,
        "Clementi",
        "地点最重要，金文泰优先",
        I.PRIMARY,
        "soft",
    )
    state = patch(state, F.BUDGET_MAX_MONTHLY_SGD, 1500, "最多1500")
    state = patch(state, F.BUDGET_MAX_MONTHLY_SGD, 1800, "预算改成1800")
    state = patch(
        state, F.LOCATION_AREA, "Jurong East", "区域改为Jurong East", strength="soft"
    )
    items = {v.field: v for v in state.values}
    assert items[F.LOCATION_AREA].importance == I.PRIMARY
    assert items[F.LOCATION_AREA].strength.value == "soft"
    assert items[F.LOCATION_AREA].value == "Jurong East"
    assert items[F.LOCATION_AREA].importance_source_message_id == "t1"
    assert items[F.BUDGET_MAX_MONTHLY_SGD].value == 1800
    assert items[F.BUDGET_MAX_MONTHLY_SGD].task_revision == 3
    assert items[F.BUDGET_MAX_MONTHLY_SGD].evidence_span == (0, len("预算改成1800"))
    assert items[F.BUDGET_MAX_MONTHLY_SGD].updated_at is not None


def test_importance_without_explicit_evidence_is_rejected():
    with pytest.raises(ValueError, match="importance"):
        patch(PreferenceState(), F.BUDGET_MAX_MONTHLY_SGD, 1500, "预算1500", I.PRIMARY)


def test_ambiguity_keeps_confirmed_value_and_is_visible():
    state = patch(PreferenceState(), F.BUDGET_MAX_MONTHLY_SGD, 1500, "最多1500")
    state = apply_preference_patch(
        state,
        PreferencePatch(
            base_revision=1,
            clarifications=(
                PreferenceClarification(
                    field=F.BUDGET_MAX_MONTHLY_SGD,
                    reason="choose budget",
                    source_message_id="t2",
                    evidence_text="1600还是1800没决定",
                ),
            ),
        ),
        client_message_id="t2",
        user_message="1600还是1800没决定",
        proposed_profile=None,
    ).state
    budget = next(
        x for x in preference_facts(state) if x.field == F.BUDGET_MAX_MONTHLY_SGD
    )
    assert (
        budget.value == 1500
        and budget.status == "confirmed"
        and budget.pending_clarification
    )
    assert budget.value_revision == 1 and budget.task_revision == 2


@pytest.mark.parametrize(
    "field",
    [
        F.LANDLORD_RESIDENT_ACCEPTED,
        F.PRIVATE_BATHROOM_REQUIRED,
        F.COOKING_REQUIRED,
        F.UTILITIES_INCLUDED_REQUIRED,
        F.TWO_OCCUPANTS_REQUIRED,
    ],
)
def test_boolean_fields_reject_numeric_and_string_coercion(field):
    for invalid in (0, 1, "true", "false", {}, []):
        with pytest.raises(ValueError):
            validate_preference_value(field, invalid)


def test_two_dimensions_do_not_collapse_or_require_absent_bathroom():
    state = patch(PreferenceState(), F.LANDLORD_RESIDENT_ACCEPTED, False, "没有屋主")
    state = patch(state, F.PRIVATE_BATHROOM_REQUIRED, False, "可没有独立卫生间")
    request = search_request_for_preferences(state)
    assert [(c.type, c.target) for c in request.criteria] == [
        ("landlord_resident", False)
    ]
    assert len(project_constraints(state)) == 2
    rows = evaluate(
        [x for x in preference_facts(state) if x.status == "confirmed"],
        {"landlord_resident": evidence(False), "private_bathroom": evidence(True)},
    ).criteria
    assert rows[0].result == "pass" and rows[1].result == "not_applicable"


@pytest.mark.parametrize(
    "actual,expected",
    [(False, "verified"), (True, "excluded"), (None, "needs_verification")],
)
def test_landlord_rejection_is_strict_three_valued(actual, expected):
    facts = {} if actual is None else {"landlord_resident": evidence(actual)}
    result = evaluate([fact(F.LANDLORD_RESIDENT_ACCEPTED, False)], facts)
    assert result.group == expected


def test_landlord_acceptance_is_permission_not_required_presence():
    result = evaluate([fact(F.LANDLORD_RESIDENT_ACCEPTED, True)], {})
    assert result.group == "verified" and result.criteria[0].result == "not_applicable"


def test_hard_failure_cannot_be_rescued_by_soft_passes_or_unknowns():
    result = evaluate(
        [
            fact(F.BUDGET_MAX_MONTHLY_SGD, 1500),
            fact(F.PRIVATE_BATHROOM_REQUIRED, True, "soft"),
            fact(F.COOKING_REQUIRED, True),
        ],
        {"monthly_rent_sgd": evidence(2000), "private_bathroom": evidence(True)},
    )
    assert result.group == "excluded"
    assert {x.result for x in result.criteria} == {"fail", "pass", "unknown"}


def test_soft_failure_is_separate_from_verified_and_unknown():
    result = evaluate(
        [fact(F.BUDGET_MAX_MONTHLY_SGD, 1500, "soft")],
        {"monthly_rent_sgd": evidence(1600)},
    )
    assert result.group == "soft_tradeoff"


@pytest.mark.parametrize(
    "kwargs", [{"expires_at": NOW - timedelta(seconds=1)}, {"expires_at": NOW}]
)
def test_stale_evidence_never_passes(kwargs):
    result = evaluate(
        [fact(F.PRIVATE_BATHROOM_REQUIRED, True)],
        {"private_bathroom": evidence(True, **kwargs)},
    )
    assert (
        result.group == "needs_verification" and result.criteria[0].freshness == "stale"
    )


@pytest.mark.parametrize(
    "capacity,policy,expected",
    [
        (2, None, "needs_verification"),
        (2, False, "excluded"),
        (2, True, "verified"),
        (1, None, "excluded"),
        (None, False, "excluded"),
    ],
)
def test_two_person_permission_not_inferred_from_capacity(capacity, policy, expected):
    facts = {}
    if capacity is not None:
        facts["max_occupants"] = evidence(capacity)
    if policy is not None:
        facts["two_occupants_allowed"] = evidence(policy)
    assert evaluate([fact(F.HOUSEHOLD_OCCUPANTS, 2)], facts).group == expected


def test_two_person_budget_never_uses_single_rent():
    result = evaluate(
        [fact(F.TWO_OCCUPANT_BUDGET, 1800)], {"monthly_rent_sgd": evidence(1500)}
    )
    assert result.group == "needs_verification"


def test_time_window_requires_aware_ordered_dates():
    for value in (
        {"start": "2026-10-20T08:30:00"},
        {"start": "2026-10-20T08:30:00+08:00", "end": "2026-10-20T07:30:00+08:00"},
    ):
        with pytest.raises((ValueError, ValidationError)):
            validate_preference_value(F.COMMUTE_TIME_WINDOW, value)
    assert (
        validate_preference_value(F.COMMUTE_TIME_SEMANTICS, "arrive_by") == "arrive_by"
    )
    # Recording user intent does not claim the provider supports execution.


def test_importance_cannot_borrow_another_fields_priority_clause():
    with pytest.raises(ValueError, match="importance"):
        patch(
            PreferenceState(),
            F.BUDGET_MAX_MONTHLY_SGD,
            1500,
            "预算1500，地点最重要",
            I.PRIMARY,
        )


@pytest.mark.parametrize(
    "field,value,quote",
    [
        (F.PRIVATE_BATHROOM_REQUIRED, False, "必须独立卫生间"),
        (F.LANDLORD_RESIDENT_ACCEPTED, True, "没有屋主"),
        (F.LANDLORD_RESIDENT_ACCEPTED, False, "接受屋主同住"),
    ],
)
def test_model_cannot_invert_explicit_room_requirement(field, value, quote):
    with pytest.raises(ValueError, match="evidence"):
        patch(PreferenceState(), field, value, quote)


def test_original_turn_span_survives_case_and_whitespace_normalization():
    from api.domain.preferences import evidence_span

    assert evidence_span("budget 1500", "Budget  1500") == (0, 12)
    assert evidence_span("1500", "预算１５００以内") == (2, 6)


def test_flexible_occupancy_does_not_execute_or_compare_none():
    flexible = PreferenceFact(
        field=F.HOUSEHOLD_OCCUPANTS,
        status="confirmed",
        strength="flexible",
        task_revision=3,
    )
    result = evaluate([flexible], {"two_occupants_allowed": evidence(False)})
    assert result.criteria[0].result == "not_applicable"

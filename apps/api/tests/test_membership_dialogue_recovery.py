import pytest

from api.domain.preferences import (
    PreferenceField,
    PreferenceOperation,
    PreferencePatch,
    PreferenceState,
    PreferenceValue,
    apply_preference_patch,
)
from api.services.rental_extraction import (
    RentalPatchModelOutput,
    recover_model_preferences,
)
from api.services.rental_fallback import evidence_only_preference_fallback


def prior():
    return PreferenceState(
        revision=2,
        values=tuple(
            PreferenceValue(
                field=field,
                value=value,
                strength=strength,
                source_message_id="prior",
                evidence_text=evidence,
            )
            for field, value, strength, evidence in [
                ("destination.school", "NUS", "hard", "每周去NUS四天"),
                ("destination.frequent", "乌节", "hard", "周末常去乌节"),
                ("commute.max_minutes", 45, "soft", "最好通勤45分钟内"),
                (
                    "commute.frequency",
                    "每周去NUS四天，周末常去乌节",
                    "hard",
                    "每周去NUS四天，周末常去乌节",
                ),
            ]
        ),
    )


def test_correct_budget_patch_is_not_overridden_by_alias_repair():
    message = "预算上限改为1800新币，绝对不能超过；NUS和乌节的出行安排不变。"
    state = prior()
    output = RentalPatchModelOutput(
        reply="已更新预算，出行安排保留。",
        patch=PreferencePatch(
            base_revision=2,
            operations=(
                PreferenceOperation(
                    op="set",
                    field="budget.max_monthly_sgd",
                    value=1800,
                    strength="hard",
                    source_message_id="current",
                    evidence_text="预算上限改为1800新币，绝对不能超过",
                ),
            ),
        ),
    )
    repaired, issues = recover_model_preferences(
        output, state=state, message=message, client_message_id="current"
    )
    assert not issues
    updated = apply_preference_patch(
        state,
        repaired.patch,
        client_message_id="current",
        user_message=message,
        proposed_profile=None,
    ).state
    values = {item.field: item for item in updated.values}
    assert values[PreferenceField.BUDGET_MAX_MONTHLY_SGD].value == 1800
    assert values[PreferenceField.BUDGET_MAX_MONTHLY_SGD].strength == "hard"
    assert PreferenceField.LOCATION_AREA not in values
    for value in state.values:
        assert values[value.field] == value


@pytest.mark.parametrize("state", [PreferenceState(), prior()])
def test_travel_references_are_not_residential_constraints(state):
    result = evidence_only_preference_fallback(
        message="NUS和乌节的出行安排不变", client_message_id="current", state=state
    )
    assert not any(
        item.field == PreferenceField.LOCATION_AREA for item in result.patch.operations
    )


def test_explicit_residential_change_still_works_for_known_destination():
    result = evidence_only_preference_fallback(
        message="我想住乌节附近", client_message_id="current", state=prior()
    )
    assert any(
        item.field == PreferenceField.LOCATION_AREA and item.value == "乌节"
        for item in result.patch.operations
    )


@pytest.mark.parametrize(
    "message,strength",
    [
        ("预算2000新币以内", "hard"),
        ("预算2000以下", "hard"),
        ("最好预算2000以内", "soft"),
    ],
)
def test_upper_limit_suffix_preserves_explicit_softness(message, strength):
    result = evidence_only_preference_fallback(
        message=message, client_message_id="current", state=PreferenceState()
    )
    budget = next(
        item
        for item in result.patch.operations
        if item.field == PreferenceField.BUDGET_MAX_MONTHLY_SGD
    )
    assert budget.value == 2000 and budget.strength == strength

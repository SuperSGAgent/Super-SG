"""Frozen language cases, independent of provider flakiness or fabricated facts."""

from test_rental_language_compatibility import parse, values


def test_frozen_importance_phrase_changes_only_priority_metadata_and_furniture_preference():
    state = parse("金文泰，最多1500，独立普通房，家具齐全")
    result = parse("地点最重要，价格其次，家具最好有", state)
    actual = values(result)
    assert actual["location.area"].value == values(state)["location.area"].value
    assert actual["location.area"].importance.value == "primary"
    assert actual["budget.max_monthly_sgd"].importance.value == "important"
    assert actual["budget.max_monthly_sgd"].strength.value == "hard"
    assert actual["budget.max_monthly_sgd"].value == 1500
    assert actual["furnishing"].strength.value == "soft"
    assert actual["furnishing"].value == "有家具"
    assert not result.pending_clarifications


def test_budget_correction_preserves_area_and_previous_hard_cap_semantics():
    state = parse("必须金文泰，最多1500")
    result = parse("预算改成1800，其他不变", state)
    assert values(result)["location.area"] == values(state)["location.area"]
    assert values(result)["budget.max_monthly_sgd"].value == 1800
    assert values(result)["budget.max_monthly_sgd"].strength.value == "hard"


def test_frozen_room_brief_does_not_ask_again_for_already_explicit_object():
    state = parse(
        "一人住，金文泰独立房间，最多1500含水电，不与屋主同住，必须独立卫生间，租一年，下月入住，价格优先"
    )
    actual = values(state)
    assert actual["rental_mode"].value == "shared"
    assert actual["rental.privacy"].value == "private_room"
    assert actual["landlord_resident.accepted"].value is False
    assert actual["private_bathroom.required"].value is True
    assert actual["utilities_included.required"].value is True


def test_exact_mixed_language_retains_person_count_soft_area_and_hard_private_room():
    result = values(parse("one person，最好 Clementi，必须 private room"))
    assert result["household.occupants"].value == 1
    assert result["location.area"].strength.value == "soft"
    assert result["rental.privacy"].value == "private_room"
    assert result["rental.privacy"].strength.value == "hard"
    assert result["rental_mode"].value == "shared"


def test_model_count_cannot_weaken_literal_two_person_eligibility():
    from api.domain.preferences import PreferenceState
    from api.services.rental_extraction import recover_model_preferences
    from api.services.rental_wire import CompactRentalOutput

    wire = CompactRentalOutput.model_validate(
        {
            "base_revision": 0,
            "operations": [
                {"f": "household.occupants", "v": 1, "s": "hard", "q": "two people"}
            ],
        }
    )
    model = wire.canonical("m")
    repaired, issues = recover_model_preferences(
        model, state=PreferenceState(), message="two people", client_message_id="m"
    )
    assert any(
        op.field.value == "household.occupants" and op.value == 2
        for op in repaired.patch.operations
    )
    assert any(issue["reason"] == "literal_value_mismatch" for issue in issues)

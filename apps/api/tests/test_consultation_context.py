"""Source-grounded failure regressions; authored scenarios, not recovered chats."""

import json

import pytest
from pydantic import ValidationError
from test_rental_advisor_dialogues import complete, inventory

from api.domain.consultation_context import consultation_packet
from api.domain.preferences import (
    PreferencePatchError,
    PreferenceState,
    apply_preference_patch,
)
from api.services.rental_advisor import advisor_prompt
from api.services.rental_extraction import recover_model_preferences
from api.services.rental_fallback import evidence_only_preference_fallback
from api.services.rental_wire import CompactRentalOutput


@pytest.mark.parametrize(
    "message",
    [
        "广告里的月租包括水电吗？还有哪些费用？",
        "月租包水电吗",
        "包括水电么",
        "Does rent include utilities?",
    ],
)
def test_information_question_is_not_a_required_property_feature(message):
    f = evidence_only_preference_fallback(
        message=message, client_message_id="m", state=PreferenceState()
    )
    assert "utilities_included.required" not in {x.field for x in f.patch.operations}
    wire = CompactRentalOutput(
        base_revision=0,
        operations=[
            {"f": "utilities_included.required", "v": True, "s": "hard", "q": message}
        ],
    )
    with pytest.raises(PreferencePatchError):
        apply_preference_patch(
            PreferenceState(),
            wire.canonical("m").patch,
            client_message_id="m",
            user_message=message,
            proposed_profile=None,
        )


@pytest.mark.parametrize(
    ("quote", "count", "accepted"),
    [
        ("带孩子和几只狗", 1, False),
        ("我想租房", 1, False),
        ("一家五口", 5, True),
        ("我们情侣", 2, True),
        ("我一个人住", 1, True),
        ("三只狗", 3, False),
        ("2 bedrooms", 2, False),
        ("两个人", 1, False),
    ],
)
def test_household_count_requires_count_of_people_not_quoted_anything(
    quote, count, accepted
):
    output = CompactRentalOutput(
        base_revision=0,
        operations=[{"f": "household.occupants", "v": count, "s": "hard", "q": quote}],
    ).canonical("m")
    if not accepted:
        with pytest.raises(PreferencePatchError):
            apply_preference_patch(
                PreferenceState(),
                output.patch,
                client_message_id="m",
                user_message=quote,
                proposed_profile=None,
            )
    else:
        assert (
            apply_preference_patch(
                PreferenceState(),
                output.patch,
                client_message_id="m",
                user_message=quote,
                proposed_profile=None,
            )
            .state.values[0]
            .value
            == count
        )


def test_unknown_wire_field_does_not_erase_valid_independent_requirement():
    wire = CompactRentalOutput.model_validate(
        {
            "base_revision": 0,
            "operations": [
                {"f": "bathrooms.minimum", "v": 3, "s": "hard", "q": "三卫"},
                {"f": "bedrooms.minimum", "v": 4, "s": "hard", "q": "四卧室"},
            ],
        }
    )
    model = wire.canonical("m")
    assert model._wire_issues == (
        {"path": "operations.0.f", "reason": "unsupported_field"},
    )
    fixed, issues = recover_model_preferences(
        model, state=PreferenceState(), message="四卧室三卫", client_message_id="m"
    )
    assert issues
    assert any(
        x.field == "bedrooms.minimum" and x.value == 4 for x in fixed.patch.operations
    )
    assert all(x.field != "private_bathroom.required" for x in fixed.patch.operations)


def test_salvage_never_accepts_unknown_envelope_or_identity_fields():
    with pytest.raises(ValidationError):
        CompactRentalOutput.model_validate(
            {
                "base_revision": 0,
                "operations": [
                    {
                        "f": "x",
                        "v": 3,
                        "s": "hard",
                        "q": "三卫",
                        "source_message_id": "other",
                    }
                ],
            }
        )
    with pytest.raises(ValidationError):
        CompactRentalOutput.model_validate({"base_revision": 0, "unknown": "anything"})


def test_context_retains_only_owned_user_reports_and_latest_topic_not_assistant_claims():
    packet = consultation_packet(
        "现在不用书房了，必须三卫",
        [
            {"role": "user", "content": "不要一卧加书房"},
            {"role": "assistant", "content": "已核实安静且有八间浴室"},
        ],
    )
    assert packet.recent_user_messages == ("不要一卧加书房",)
    assert any("现在不用书房" in x for x in packet.unprojected_details)
    assert "八间" not in packet.model_dump_json()
    assert packet.authority == "user_reports_only_not_verified_listing_facts"


def test_advisor_context_actually_contains_current_concern_and_prior_user_details():
    packet = json.loads(
        advisor_prompt(
            complete(),
            "湖景高层仍有噪音吗？",
            inventory("primary"),
            ({"role": "user", "content": "三只大型犬"},),
        )
    )
    context = packet["consultation_context"]
    assert context["information_topics"] == ["noise"]
    assert context["recent_user_messages"] == ["三只大型犬"]
    assert context["current_message"] == "湖景高层仍有噪音吗？"
    assert "candidate_aggregates" in packet


@pytest.mark.parametrize(
    ("field", "value", "quote"),
    [
        ("commute.max_minutes", 5, "步行到MRT"),
        ("destination.frequent", "Jurong Lake Garden", "靠近Jurong Lake Garden"),
    ],
)
def test_model_cannot_turn_qualitative_nearness_into_minutes_or_travel_intent(
    field, value, quote
):
    model = CompactRentalOutput.model_validate(
        {
            "base_revision": 0,
            "operations": [{"f": field, "v": value, "s": "soft", "q": quote}],
        }
    ).canonical("m")
    with pytest.raises(PreferencePatchError):
        apply_preference_patch(
            PreferenceState(),
            model.patch,
            client_message_id="m",
            user_message=quote,
            proposed_profile=None,
        )
    repaired, issues = recover_model_preferences(
        model, state=PreferenceState(), message=quote, client_message_id="m"
    )
    assert issues
    assert field not in {x.field for x in repaired.patch.operations}


def test_cost_question_recovery_preserves_other_facts_without_creating_a_clarification():
    message = "我想整租，广告月租包水电吗？"
    model = CompactRentalOutput.model_validate(
        {
            "base_revision": 0,
            "operations": [
                {"f": "rental_mode", "v": "whole_unit", "s": "hard", "q": "整租"},
                {
                    "f": "utilities_included.required",
                    "v": True,
                    "s": "hard",
                    "q": "广告月租包水电吗",
                },
            ],
        }
    ).canonical("m")
    repaired, issues = recover_model_preferences(
        model, state=PreferenceState(), message=message, client_message_id="m"
    )
    assert issues and [x.field for x in repaired.patch.operations] == ["rental_mode"]
    assert not repaired.patch.clarifications

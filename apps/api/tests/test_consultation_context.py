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


def test_chinese_adjacent_mrt_access_is_retained_without_inventing_minutes():
    f = evidence_only_preference_fallback(
        message="想步行到MRT", client_message_id="m", state=PreferenceState()
    )
    assert (
        next(x.value for x in f.patch.operations if x.field == "transit.mrt")
        == "想步行到MRT"
    )
    assert not any(
        x.field in {"commute.max_minutes", "commute.mode"} for x in f.patch.operations
    )


def test_distinct_access_and_noise_clauses_do_not_cancel_the_transit_requirement():
    f = evidence_only_preference_fallback(
        message="想步行到MRT，担心地铁噪音",
        client_message_id="m",
        state=PreferenceState(),
    )
    assert (
        next(x.value for x in f.patch.operations if x.field == "transit.mrt")
        == "想步行到MRT"
    )
    assert not f.patch.clarifications


def test_omitted_couple_and_qualified_cooking_requirements_are_restored_not_inferred_from_pets():
    f = evidence_only_preference_fallback(
        message="我们情侣想租一间可以做饭的房间，预算1000",
        client_message_id="m",
        state=PreferenceState(),
    )
    values = {x.field: x.value for x in f.patch.operations}
    assert values["household.occupants"] == 2
    assert values["cooking.required"] is True
    f = evidence_only_preference_fallback(
        message="夫妻带孩子找房", client_message_id="m", state=PreferenceState()
    )
    assert "household.occupants" not in {x.field for x in f.patch.operations}


def test_unknown_clarification_does_not_discard_independent_valid_values():
    model = CompactRentalOutput.model_validate(
        {
            "base_revision": 0,
            "operations": [{"f": "bedrooms.minimum", "v": 3, "s": "hard", "q": "三卧"}],
            "clarifications": [
                {"f": "bathrooms.minimum", "q": "两卫", "reason": "unprojected"}
            ],
        }
    ).canonical("m")
    assert model.patch.operations[0].value == 3
    assert model._wire_issues[0]["path"] == "clarifications.0.f"


def test_model_packets_do_not_leak_internal_rejected_candidate_ids_or_mutate_preferences():
    from uuid import uuid4

    from api.services.rental_extraction import preference_model_context

    state = complete()
    hidden_id = uuid4()
    state.consultation.listing_feedback.rejected_listing_ids = (hidden_id,)
    before = state.model_dump_json()
    assert str(hidden_id) not in advisor_prompt(state, "谢谢", inventory("primary"), ())
    assert str(hidden_id) not in preference_model_context(state, "m", compact=True)
    assert state.model_dump_json() == before


def test_natural_room_phrase_and_negative_study_exclusion_preserve_object_and_bedrooms():
    f = evidence_only_preference_fallback(
        message="我们情侣想租一间可以做饭的房间，预算1000",
        client_message_id="m",
        state=PreferenceState(),
    )
    assert (
        next(x.value for x in f.patch.operations if x.field == "rental_mode")
        == "shared"
    )
    f = evidence_only_preference_fallback(
        message="真正两卧，不要一卧加书房",
        client_message_id="m",
        state=PreferenceState(),
    )
    assert (
        next(x.value for x in f.patch.operations if x.field == "bedrooms.minimum") == 2
    )


def test_actual_browser_pet_and_quiet_followup_retains_unscreened_details():
    message = "家里还有一只小狗，需要安静一点。宠物是否允许要核实，别当成已经确认可以养。"
    packet = consultation_packet(message)
    assert any("一只小狗" in detail for detail in packet.unprojected_details)
    assert any("安静" in detail for detail in packet.unprojected_details)
    assert "noise" not in packet.information_topics  # Quiet preference is not a factual noise question.
    assert "pet_permission" in packet.information_topics
    from api.domain.consultation_strategy import context_detail_note

    assert "尚未自动筛选或核实" in context_detail_note(packet)


def test_unparsed_followup_does_not_force_a_form_or_claim_requirements_applied():
    fallback = evidence_only_preference_fallback(
        message="家里还有一只小狗，需要安静一点",
        client_message_id="browser-followup",
        state=PreferenceState(),
    )
    assert "原话和已有条件都已保留" in fallback.reply
    assert "不会当作已满足" in fallback.reply
    assert "区域：" not in fallback.reply
    assert "分开写明" not in fallback.reply

"""Natural-language regressions; no provider, database or environment writes."""

import json

import pytest

from api.domain.preferences import (
    PreferenceOperation,
    PreferencePatch,
    PreferenceState,
    apply_preference_patch,
)
from api.services.rental_extraction import (
    RentalPatchModelOutput,
    record_extraction_failure,
    recover_model_preferences,
)
from api.services.rental_fallback import evidence_only_preference_fallback
from api.services.rental_preferences import consultation_decision


def parse(message, state=None):
    state = state or PreferenceState()
    result = evidence_only_preference_fallback(
        message=message, client_message_id="current", state=state
    )
    return apply_preference_patch(
        state,
        result.patch,
        client_message_id="current",
        user_message=message,
        proposed_profile=result.profile,
    ).state


def values(state):
    return {item.field.value: item for item in state.values}


def test_exact_reported_nus_dialogue_retains_all_requirements():
    prior = parse("我想在NUS找房")
    before = prior.model_dump_json()
    message = "预算1500左右，最好通勤30分钟，租一个房间，租期一年"
    state = parse(message, prior)
    actual = values(state)
    assert actual["destination.school"].value == "NUS"
    assert (
        actual["budget.max_monthly_sgd"].value,
        actual["budget.max_monthly_sgd"].strength,
    ) == (1500, "soft")
    assert (
        actual["commute.max_minutes"].value,
        actual["commute.max_minutes"].strength,
    ) == (30, "soft")
    assert actual["rental_mode"].value == "shared"
    assert actual["lease.term"].value == "一年"
    assert not state.pending_clarifications
    assert consultation_decision(state, message=message).missing_fields == ("rental.privacy",)
    assert prior.model_dump_json() == before


@pytest.mark.parametrize(
    "message,minutes,strength",
    [
        ("最好通勤30分钟", 30, "soft"),
        ("希望通勤半小时左右", 30, "soft"),
        ("尽量通勤三十分钟以内", 30, "soft"),
        ("通勤最好不超过半小时", 30, "soft"),
        ("prefer a 30-minute commute", 30, "soft"),
        ("ideally commute within half an hour", 30, "soft"),
        ("commute around 45 minutes", 45, "soft"),
        ("最好通勤１小时", 60, "soft"),
        ("通勤必须在30分钟内", 30, "hard"),
        ("通勤最多半小时", 30, "hard"),
        ("must commute within 1 hour", 60, "hard"),
    ],
)
def test_commute_duration_and_strength_variants(message, minutes, strength):
    item = values(parse(message))["commute.max_minutes"]
    assert (item.value, item.strength) == (minutes, strength)
    assert item.evidence_text in message


@pytest.mark.parametrize(
    "message",
    [
        "租一个房间",
        "想租一间房",
        "租个房间",
        "找一间普通房",
        "想租主人房",
        "rent a room",
        "looking for a single room",
        "rent one bedroom in a shared flat",
    ],
)
def test_room_variants_do_not_invent_apartment_bedrooms(message):
    state = parse(message)
    assert values(state)["rental_mode"].value == "shared"
    assert "bedrooms.minimum" not in values(state)


@pytest.mark.parametrize(
    "message,term",
    [
        ("租期一年", "一年"),
        ("租一年", "一年"),
        ("租期12个月", "12个月"),
        ("打算租半年", "半年"),
        ("租期两年", "两年"),
        ("lease for one year", "one year"),
        ("12-month lease", "12-month"),
        ("rent a room for 6 months", "6 months"),
    ],
)
def test_explicit_lease_preserves_literal_text(message, term):
    item = values(parse(message))["lease.term"]
    assert item.value == term
    assert item.evidence_text in message


@pytest.mark.parametrize(
    "message,field",
    [
        ("通勤30到45分钟", "commute.max_minutes"),
        ("不要通勤30分钟", "commute.max_minutes"),
        ("通勤最好必须30分钟", "commute.max_minutes"),
        ("通勤最多300分钟", "commute.max_minutes"),
        ("commute at least 30 minutes", "commute.max_minutes"),
        ("租期一年或两年", "lease.term"),
        ("不想租一年", "lease.term"),
        ("租期6到12个月", "lease.term"),
        ("lease 6-12 months", "lease.term"),
        ("不是租一个房间", "rental_mode"),
        ("租一个房间或者整租", "rental_mode"),
    ],
)
def test_uncertain_language_does_not_become_a_value(message, field):
    state = parse(message)
    assert field not in values(state)
    assert field in {item.field.value for item in state.pending_clarifications}


def test_language_updates_preserve_other_fields_and_cancellation_is_explicit():
    state = parse("NUS，预算1500左右，最好通勤30分钟，租一个房间，租期一年")
    changed = parse("通勤改为必须不超过45分钟，租期改为半年", state)
    assert values(changed)["commute.max_minutes"].value == 45
    assert values(changed)["commute.max_minutes"].strength == "hard"
    assert values(changed)["lease.term"].value == "半年"
    for field in ["budget.max_monthly_sgd", "rental_mode", "destination.school"]:
        assert values(changed)[field] == values(state)[field]
    cleared = parse("取消通勤限制，取消租期要求", changed)
    assert "commute.max_minutes" not in values(cleared)
    assert "lease.term" not in values(cleared)
    assert len(values(cleared)) == 3


def operation(field, value, evidence, strength="hard", message_id="current"):
    return PreferenceOperation(
        op="set",
        field=field,
        value=value,
        strength=strength,
        evidence_text=evidence,
        source_message_id=message_id,
    )


def recovered(
    message, operations=(), state=None, revision=None, clarifications=(), profile=None
):
    state = state or PreferenceState()
    output = RentalPatchModelOutput(
        reply="不应使用的旧追问",
        profile=profile,
        patch=PreferencePatch(
            base_revision=state.revision if revision is None else revision,
            operations=operations,
            clarifications=clarifications,
        ),
    )
    fixed, issues = recover_model_preferences(
        output, state=state, message=message, client_message_id="current"
    )
    next_state = apply_preference_patch(
        state,
        fixed.patch,
        client_message_id="current",
        user_message=message,
        proposed_profile=fixed.profile,
    ).state
    return next_state, issues, fixed


def test_bad_commute_strength_keeps_valid_semantic_fields_beyond_literal_vocabulary(
    caplog,
):
    message = "最好通勤半小时，租约为接下来两个学期，要能养猫"
    operations = [
        operation("commute.max_minutes", 30, "半小时"),
        operation("lease.term", "两个学期", "租约为接下来两个学期"),
        operation("policy.pets", "允许养猫", "要能养猫"),
    ]
    state, issues, fixed = recovered(message, operations)
    actual = values(state)
    assert set(actual) == {"commute.max_minutes", "lease.term", "policy.pets"}
    assert actual["commute.max_minutes"].strength == "soft"
    assert actual["lease.term"].value == "两个学期"
    assert actual["policy.pets"].value == "允许养猫"
    assert not state.pending_clarifications
    assert "旧追问" not in fixed.reply
    assert issues[0] == {
        "path": "patch.operations.0.strength",
        "reason": "explicit_strength_mismatch",
        "field": "commute.max_minutes",
        "expected_strength": "soft",
        "actual_strength": "hard",
    }
    record_extraction_failure("PREFERENCE.PATCH_REJECTED", issues)
    for private in [message, "两个学期", "允许养猫", "半小时"]:
        assert private not in caplog.text + json.dumps(issues, ensure_ascii=False)


@pytest.mark.parametrize("kind", ["wrong_strength", "omitted", "clarified"])
def test_complete_nus_message_repaired_once_without_reasking(kind):
    prior = parse("我想在NUS找房")
    message = "预算1500左右，最好通勤30分钟，租一个房间，租期一年"
    ops = (
        [operation("commute.max_minutes", 30, "最好通勤30分钟")]
        if kind == "wrong_strength"
        else []
    )
    clarifications = (
        [
            {
                "field": "commute.max_minutes",
                "reason": "不理解",
                "evidence_text": "最好通勤30分钟",
                "source_message_id": "current",
            }
        ]
        if kind == "clarified"
        else []
    )
    state, issues, _ = recovered(
        message, ops, state=prior, clarifications=clarifications
    )
    assert len(values(state)) == 5
    assert state.revision == prior.revision + 1
    assert not state.pending_clarifications
    assert values(state)["commute.max_minutes"].strength == "soft"
    assert values(state)["rental_mode"].value == "shared"
    assert values(state)["lease.term"].value == "一年"
    assert consultation_decision(state, message=message).missing_fields == ("rental.privacy",)
    assert issues


@pytest.mark.parametrize(
    "message", ["最好通勤30到45分钟", "不要通勤30分钟", "通勤最好必须30分钟"]
)
def test_invalid_model_duration_is_clarified_but_other_fields_survive(message):
    full = message + "，租约两个学期"
    state, issues, _ = recovered(
        full,
        [
            operation("commute.max_minutes", 30, message),
            operation("lease.term", "两个学期", "租约两个学期"),
        ],
    )
    assert "commute.max_minutes" not in values(state)
    assert values(state)["lease.term"].value == "两个学期"
    assert [x.field for x in state.pending_clarifications] == ["commute.max_minutes"]
    assert issues


def test_stale_revision_cannot_salvage_model_fields():
    state, issues, _ = recovered(
        "租约两个学期，租一个房间",
        [operation("lease.term", "两个学期", "租约两个学期")],
        revision=50,
    )
    assert "lease.term" not in values(state)
    assert values(state)["rental_mode"].value == "shared"
    assert issues == ({"path": "patch.base_revision", "reason": "stale_revision"},)


@pytest.mark.parametrize(
    "bad",
    [
        operation("lease.term", "PRIVATE", "ungrounded PRIVATE"),
        operation("lease.term", "PRIVATE", "租期一年", message_id="old-turn"),
    ],
)
def test_ungrounded_fields_are_replaced_only_by_current_literal_evidence(bad):
    state, issues, _ = recovered("租期一年，租一个房间", [bad])
    assert values(state)["lease.term"].value == "一年"
    assert values(state)["rental_mode"].value == "shared"
    assert "PRIVATE" not in json.dumps(issues)


def test_lease_is_retained_as_pending_evidence_in_search():
    from test_screening import evaluate, snapshot

    from api.services.rental_search import search_request_for_preferences

    state = parse("租期一年，最好通勤半小时")
    request = search_request_for_preferences(state)
    decision = evaluate(snapshot(), request.criteria)
    assert decision.overall_hard_outcome == "UNKNOWN"
    assert any(
        x.evidence.field == "lease.term" and "租期要求待确认" in x.explanation
        for x in decision.decisions
    )


def test_soft_commute_display_does_not_say_mandatory_maximum():
    from api.services.rental_preferences import project_constraints

    display = project_constraints(parse("最好通勤半小时"))[0]
    assert display["label"] == "通勤偏好"
    assert display["numericValue"] == 30
    assert display["strength"] == "soft"
    assert "最多" not in display["value"]


def test_model_cannot_change_explicit_room_to_whole_unit():
    state, issues, _ = recovered(
        "租一个房间", [operation("rental_mode", "whole_unit", "租一个房间")]
    )
    assert values(state)["rental_mode"].value == "shared"
    assert issues[0]["reason"] == "rental_mode_value_mismatch"


def test_model_cannot_resolve_unanswered_room_alternatives():
    message = "租一个房间或者整租"
    state, issues, _ = recovered(
        message, [operation("rental_mode", "whole_unit", message)]
    )
    assert "rental_mode" not in values(state)
    assert state.pending_clarifications[0].field == "rental_mode"
    assert issues[0]["reason"] == "ambiguous_rental_mode"


def test_english_number_words_are_not_substrings_of_other_words():
    state = parse("commute someone minutes，lease someone months")
    assert not state.values

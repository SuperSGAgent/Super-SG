import pytest
from test_candidate_pool import fixture_pool
from test_rental_decision_pipeline import cooking_state, room

from api.domain.conversation_agent import ConversationContext, SearchHomes
from api.domain.cooking_need import effective_cooking_minimum, quoted_cooking_minimum
from api.domain.preference_identity import state_identity
from api.domain.rental_decision import decision_evidence
from api.domain.rental_need_changes import RentalNeedChanges
from api.services.candidate_pool import shortlist_rows
from api.services.conversation_input_view import (
    first_timeout_retry_allowed,
    input_context_view,
)
from api.services.conversation_tools import ConversationTools


def test_actual_adapter_preserves_changed_capability_with_same_true_and_strength():
    old = cooking_state(quote="必须能日常炒菜")
    message = "恢复按最新条件找。有窗是加分；做饭只要能小煮即可，之前必须炒菜的要求取消。"
    tools = ConversationTools(ConversationContext(preferences=old), message=message, message_id="new")
    change = RentalNeedChanges(cooking_minimum="light", cooking_required=True)
    result = tools.execute(change.to_action(message, prior_state=old))
    assert result["status"] == "staged_not_committed"
    assert effective_cooking_minimum(tools.state) == "light"
    current = tools.state.values[0]
    assert current.value is True and current.strength == "hard"
    assert current.source_message_id == "new" and current.evidence_text == message
    assert state_identity(old) != state_identity(tools.state)
    assert decision_evidence(room(description="只能小煮，不可炒菜"), old).automatic_route == "excluded_known_conflict"
    assert decision_evidence(room(description="只能小煮，不可炒菜"), tools.state).automatic_route == "eligible_for_measurement"
    assert old.values[0].source_message_id == "source"  # staging never mutates prior


def test_unrelated_update_cannot_claim_or_execute_unsaved_cooking_downgrade():
    from api.domain.cooking_need import validate_cooking_transition
    old = cooking_state(quote="必须炒菜")
    message = "有窗最好；做饭只要能小煮即可，之前必须炒菜的要求取消"
    tools = ConversationTools(ConversationContext(preferences=old), message=message, message_id="new")
    tools.execute(RentalNeedChanges(amenities_preference="有窗", soft_fields=("amenities_preference",)).to_action("有窗最好"))
    with pytest.raises(ValueError, match="COOKING_MINIMUM_CHANGE_NOT_SAVED"):
        validate_cooking_transition(old, tools.state, message)
    with pytest.raises(ValueError, match="COOKING_MINIMUM_CHANGE_NOT_SAVED"):
        tools.execute(SearchHomes(tool="listings.search"))


def test_real_failed_wire_proposal_accepts_minimum_named_evidence_without_duplicate_boolean():
    from api.domain.rental_need_changes import ConversationWireStep
    message = "现在只需能小煮即可，取消之前必须炒菜的要求。预算不变，有窗加分，看看能否在原来的选择上换个更宽敞的房间，顺便比较通勤。"
    step = ConversationWireStep.model_validate({"action": "tools", "calls": [{
        "tool": "preferences.propose", "cooking_required": True, "cooking_minimum": "light",
        "amenities_preference": "有窗", "soft_fields": ["amenities_preference"],
        "evidence_clauses": {"cooking_minimum": 0, "cooking_required": 0, "amenities_preference": 3},
        "context_clause_indices": [4]}]})
    call = step.canonical(message).calls[0]
    cooking = [op for op in call.operations if op.f.value == "cooking.required"]
    assert len(cooking) == 1 and cooking[0].v is True
    assert cooking[0].q == "现在只需能小煮即可"
    old = cooking_state(quote="每天需要炒菜")
    tools = ConversationTools(ConversationContext(preferences=old), message=message, message_id="fixed")
    assert tools.execute(call)["status"] == "staged_not_committed"
    assert effective_cooking_minimum(tools.state) == "light"


def test_minimum_named_strength_and_clear_use_same_canonical_field():
    call = RentalNeedChanges(cooking_minimum="light", soft_fields=("cooking_minimum",),
        evidence_clauses={"cooking_minimum": 0}).to_action("只需小煮即可")
    assert len(call.operations) == 1
    assert call.operations[0].f.value == "cooking.required" and call.operations[0].s == "soft"
    clear = RentalNeedChanges(clear_fields=("cooking_minimum",)).to_action("取消做饭要求")
    assert clear.operations[0].f.value == "cooking.required" and clear.operations[0].o == "remove"


@pytest.mark.parametrize("quote, expected", [
    ("做饭只要能小煮即可，之前必须炒菜的要求取消", "light"),
    ("之前必须炒菜的要求取消，只需小煮", "light"),
    ("必须能正常做晚饭，不是只煮面", "normal"),
    ("假设只需小煮会怎样？", None),
    ("取消小煮要求", None),
    ("能正常做饭吗？", None),
    ("必须正常做饭；只需小煮", None),
])
def test_cooking_clause_polarity_and_conflict(quote, expected):
    assert quoted_cooking_minimum(quote) == expected


@pytest.mark.parametrize("quote,expected", [("无煮。", "excluded_known_conflict"),
    ("取消无煮规定", "eligible_for_measurement"), ("无煮饭限制", "eligible_for_measurement")])
def test_independent_no_cooking_source_gold(quote, expected):
    assert decision_evidence(room(description=quote), cooking_state()).automatic_route == expected


def test_explicit_male_student_restriction_not_just_the_word_male():
    row = room(description="租一个男学生，月租1100，无煮。")
    decision = decision_evidence(row, cooking_state(), reports=("我一个女生",))
    assert {r.condition for r in decision.restrictions} == {"cooking", "roommate_occupant"}


def test_local_light_cooking_exception_does_not_authorize_full_cooking_or_other_room():
    source = "不可以煮（可以小煮快熟面用后需清理干净）"
    assert decision_evidence(room(description=source), cooking_state(quote="只需小煮")).automatic_route == "eligible_for_measurement"
    assert decision_evidence(room(description=source), cooking_state()).automatic_route == "excluded_known_conflict"
    assert decision_evidence(room(description="不可煮。另一间允许小煮"), cooking_state(quote="只需小煮")).automatic_route != "eligible_for_measurement"


def test_single_occupant_cannot_use_explicit_couple_only_offer():
    from api.domain.preferences import PreferenceState, PreferenceValue
    state = PreferenceState(values=(PreferenceValue(field="household.occupants", value=1,
        strength="hard", source_message_id="one", evidence_text="我一个人住"),))
    result = decision_evidence(room(description="只限夫妇1300/月"), state)
    assert result.automatic_route == "excluded_known_conflict"
    assert result.restrictions[0].quote == "只限夫妇"


@pytest.mark.parametrize("message", ["请给别的新选择，不要再重复已经展示过的房源", "继续用1420和45分钟找些别的", "不要只重复旧房源"])
def test_novelty_adverbs_do_not_hide_explicit_new_options(message):
    from api.domain.rental_followthrough import explicit_more_options
    assert explicit_more_options(message)


@pytest.mark.parametrize("message", ["不用找别的，只核对刚才那套", "不要再看其他房源", "不需要更多选择"])
def test_negated_novelty_does_not_discard_current_baseline(message):
    from api.domain.rental_followthrough import explicit_more_options
    assert not explicit_more_options(message)


@pytest.mark.parametrize("kwargs,quote", [
    ({"cooking_minimum": "light"}, "必须炒菜"),
    ({"cooking_minimum": "normal"}, "取消炒菜要求"),
    ({"cooking_minimum": "light", "cooking_required": False}, "只需小煮"),
    ({"cooking_minimum": "light", "clear_fields": ("cooking.required",)}, "只需小煮"),
    ({"cooking_minimum": "light", "evidence_clauses": {"cooking_required": -1}}, "只需小煮"),
])
def test_native_minimum_rejects_ungrounded_or_conflicting_values(kwargs, quote):
    with pytest.raises(ValueError):
        RentalNeedChanges(**kwargs).to_action(quote)


@pytest.mark.parametrize("field", ["title", "description"])
@pytest.mark.parametrize("text", ["现招一名女生", "只招1名女士", "限一位女生", "招两名女性"])
def test_raw_restriction_gold_before_measurement(field, text):
    row = room(**{field: text})
    decision = decision_evidence(row, cooking_state(), reports=("我一个男生自己住",))
    assert decision.automatic_route == "excluded_known_conflict"
    evidence = next(r for r in decision.restrictions if r.condition == "roommate_occupant")
    assert getattr(row, field)[slice(*evidence.span)] == evidence.quote


@pytest.mark.parametrize("text", ["屋主一名女生", "不限一名女生", "不再只招一名女生", "女生优先", "普通房限女生，另有主人房不限"])
def test_owner_negation_preference_and_mixed_scope_are_not_hard_conflicts(text):
    assert decision_evidence(room(description=text), cooking_state(), reports=("我一个男生",)).automatic_route == "eligible_for_measurement"


def test_prior_selected_lead_is_currently_read_alongside_upgrades_not_blindly_reused():
    tools, rows = fixture_pool()
    tools.baseline_listing_ids = (rows[-1].listing_id,)
    assert shortlist_rows(tools)[0] == rows[-1]
    assert len(shortlist_rows(tools)) == 4
    assert tools.observations == {}  # historical IDs never grant route facts
    rows[-1].hard_failure_reasons = ("incompatible_household",)
    assert rows[-1] not in shortlist_rows(tools)


@pytest.mark.parametrize("flag", ["discovery_advance", "context_reset"])
def test_new_options_and_reset_do_not_force_a_previous_winner(flag):
    tools, rows = fixture_pool()
    tools.baseline_listing_ids = (rows[-1].listing_id,)
    setattr(tools, flag, True)
    assert rows[-1] not in shortlist_rows(tools)


def test_explicit_novelty_excludes_displayed_ids_even_when_hard_identity_changed():
    from api.services.candidate_pool import previously_detailed_ids
    tools, rows = fixture_pool()
    tools.discovery_advance = True
    tools.baseline_listing_ids = (rows[0].listing_id,)
    assert str(rows[0].listing_id) in previously_detailed_ids(tools)
    assert rows[0] not in shortlist_rows(tools)
    tools.context_reset = True
    assert previously_detailed_ids(tools) == set()


@pytest.mark.parametrize("message,allowed", [
    ("能否把刚才那条广告的做饭限制解释清楚？只核对旧广告，不要搜索。", True),
    ("核对之前的房源，只看广告做饭限制", True),
    ("不要核对旧广告，不要搜索", False),
    ("假设核对旧广告会怎样？", False),
    ("看看有没有新的广告", False),
])
def test_old_source_consultation_is_not_new_discovery_permission(message, allowed):
    from api.domain.rental_followthrough import source_consultation_requested
    assert source_consultation_requested(message) is allowed


def test_last_slot_defers_multiple_details_without_duplicating_an_existing_comparison():
    from types import SimpleNamespace
    from uuid import uuid4

    from api.domain.conversation_agent import CompareCommutes, ReadHome
    from api.services.selection_commutes import detail_slot_comparison
    read = ReadHome(tool="listings.detail", listing_id=uuid4())
    planned = CompareCommutes(tool="commute.compare", listing_ids=(uuid4(),))
    args = {"tools_remaining": 1, "seconds_remaining": 25, "tokens_remaining": 7000,
        "remaining_calls": (read, planned), "control_allows_work": True}
    assert detail_slot_comparison(read, None, SimpleNamespace(), **args) is planned
    assert detail_slot_comparison(read, None, SimpleNamespace(), **(args | {"control_allows_work": False})) is None


def test_compact_initial_context_retains_source_fields_without_execution_bookkeeping():
    original = {"preferences": {"revision": 1}, "pending_input": {"message": "下个月中"},
        "historical_candidate_refs": [{"listing_id": "owned"}],
        "comparison_history": ["many UUIDs"], "discovery_history": ["more UUIDs"],
        "recent_dialogue": ["paired separately"]}
    compact = input_context_view(original)
    assert compact == {k: v for k, v in original.items() if k not in {"comparison_history", "discovery_history", "recent_dialogue"}}
    assert "comparison_history" in original


@pytest.mark.parametrize("override,allowed", [({}, True), ({"step": 1}, False),
    ({"code": "LLM.UNAVAILABLE"}, False), ({"has_generation": True}, False),
    ({"tools_used": 1}, False), ({"seconds_remaining": 23.9}, False),
    ({"max_calls": 2}, False)])
def test_first_timeout_recovery_is_bounded_and_never_replays_tools(override, allowed):
    args = {"step": 0, "code": "LLM.TIMEOUT", "has_generation": False, "tools_used": 0,
        "calls_used": 1, "max_calls": 4, "seconds_remaining": 30}
    assert first_timeout_retry_allowed(**(args | override)) is allowed

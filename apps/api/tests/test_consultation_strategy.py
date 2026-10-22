"""Strategies must change real decisions without weakening fact/permission gates."""

import json

from test_rental_advisor_dialogues import complete, inventory
from test_rental_language_compatibility import parse

from api.domain.preferences import PreferenceState
from api.domain.rental_advisor import AdvisorProposal
from api.services.rental_advisor import advisor_prompt, choose_decision
from api.services.rental_wire import CompactRentalOutput


def test_model_can_select_another_permitted_question_not_just_agree_with_default():
    state = parse("想租房间")
    result = inventory()
    default = choose_decision(state, "想租房间", result)
    packet = json.loads(advisor_prompt(state, "想租房间", result, ()))
    alternative = next(
        q["field"]
        for q in packet["options"]["questions"]
        if q["field"] != default.questions[0].field
    )
    decision = choose_decision(
        state,
        "想租房间",
        result,
        proposal=AdvisorProposal(action="ask", question_fields=(alternative,)),
        model_status="model",
    )
    assert decision.questions[0].field == alternative
    assert "MODEL_QUESTION_SELECTED" in decision.reason_codes
    assert not decision.candidate_ids


def test_model_may_defer_strategy_but_cannot_invent_a_permitted_question():
    state = complete()
    result = inventory("primary")
    assert choose_decision(state, "谢谢", result).action == "recommend"
    decision = choose_decision(
        state,
        "谢谢",
        result,
        proposal=AdvisorProposal(action="advise", advice="defer"),
        model_status="model",
    )
    assert decision.action == "advise" and not decision.candidate_ids
    invalid = choose_decision(
        state,
        "谢谢",
        result,
        proposal=AdvisorProposal(
            action="ask", question_fields=("budget.max_monthly_sgd",)
        ),
        model_status="model",
    )
    assert invalid.action == "recommend" and invalid.model_status == "fallback"


def test_direct_cost_question_is_answered_without_claiming_tools_or_asking_budget():
    d = choose_decision(
        parse("整租"),
        "广告月租包水电吗？还有哪些费用？",
        inventory(),
        extraction_status="rules",
    )
    assert d.action == "advise" and not d.questions and not d.candidate_ids
    assert "不能确认" in d.summary and "一次性" in d.summary and "待核实" in d.summary
    assert "每月租金预算大约多少" not in d.summary


def test_noise_detail_is_not_mistaken_for_verified_match_even_with_eligible_rows():
    d = choose_decision(
        complete(), "至少四卧三卫，湖景高层会吵吗？", inventory("primary")
    )
    assert d.action == "advise" and not d.candidate_ids
    assert "不能证明" in d.summary and "三卫" in d.summary and "未自动筛选" in d.summary


def test_pet_question_without_rental_intent_confirms_task_not_specific_listing():
    d = choose_decision(
        PreferenceState(), "我有两只猫，哪些公寓对猫友好？", inventory()
    )
    assert d.action == "ask" and len(d.questions) == 1
    assert "租还是买" in d.questions[0].question
    assert "没有取得" in d.summary


def test_budget_range_clarification_acknowledges_given_range_and_only_asks_strength():
    state = parse("预算3500到5500，整租")
    d = choose_decision(state, "预算3500到5500，整租", inventory())
    assert d.questions[0].field == "budget.max_monthly_sgd"
    assert "区间已保留" in d.summary and "筛选强度" in d.summary
    assert "每月租金预算大约多少" not in d.summary


def test_compact_single_call_strategy_is_optional_and_invalid_strategy_preserves_patch():
    valid = CompactRentalOutput.model_validate(
        {"base_revision": 0, "advisor": {"action": "advise", "advice": "evidence_gap"}}
    ).canonical("m")
    assert valid.advisor.advice == "evidence_gap"
    invalid = CompactRentalOutput.model_validate(
        {
            "base_revision": 0,
            "advisor": {"action": "execute_sql"},
            "operations": [
                {"f": "rental_mode", "v": "whole_unit", "s": "hard", "q": "整租"}
            ],
        }
    ).canonical("m")
    assert invalid.advisor._validation_failed
    assert invalid.patch.operations[0].value == "whole_unit"


def test_old_range_context_does_not_survive_latest_scalar_correction():
    from api.domain.consultation_context import consultation_packet

    packet = consultation_packet(
        "预算改成最多5000", [{"role": "user", "content": "预算3500到5500"}]
    )
    assert not any("3500" in x for x in packet.unprojected_details)


def test_preview_request_never_upgrades_to_recommendation_from_model_proposal():
    d = choose_decision(
        parse("NUS"),
        "先看几套",
        inventory("pending"),
        proposal=AdvisorProposal(action="recommend"),
        model_status="model",
    )
    assert d.action == "preview" and d.model_status == "fallback"


def test_optional_model_strategy_cannot_cancel_explicit_preview_control():
    d = choose_decision(
        parse("NUS"),
        "先看几套",
        inventory("pending"),
        proposal=AdvisorProposal(action="advise", advice="defer"),
        model_status="model",
    )
    assert d.action == "preview" and d.candidate_ids


def test_known_pet_species_does_not_become_repeated_question_or_qualified_match():
    from api.domain.preferences import PreferenceClarification
    state = complete()
    pending = PreferenceClarification(field='policy.pets', source_message_id='old',
        evidence_text='我们带一只猫', reason='是否需要允许猫？')
    state = state.model_copy(update={'pending_clarifications': (pending,)})
    decision = choose_decision(state, '先按这些条件找房', inventory('primary'))
    assert not decision.questions
    assert decision.action == 'preview' and decision.candidate_ids
    assert decision.blockers == ('policy.pets',)
    assert '初步' in decision.summary and '不代表' in decision.summary


def test_internal_format_failure_is_not_a_question_or_a_verified_recommendation():
    from api.domain.preferences import PreferenceClarification
    state = complete().model_copy(update={'pending_clarifications': (
        PreferenceClarification(field='furnishing', source_message_id='old',
            evidence_text='最好有家具', reason='结构未通过校验'),)})
    decision = choose_decision(state, '继续找找', inventory('primary'),
        extraction_status='rules', previous_state=PreferenceState())
    assert decision.action == 'preview' and not decision.questions
    assert decision.blockers == ('furnishing',)
    assert '结构' not in decision.summary and '校验' not in decision.summary


def test_genuine_new_pet_choice_remains_a_question():
    from api.domain.preferences import PreferenceClarification
    state = complete().model_copy(update={'pending_clarifications': (
        PreferenceClarification(field='policy.pets', source_message_id='new',
            evidence_text='带猫还是带狗还没决定', reason='尚未决定宠物'),)})
    decision = choose_decision(state, '带猫还是带狗还没决定', inventory('primary'))
    assert decision.action == 'ask' and decision.questions[0].field == 'policy.pets'
    assert not decision.candidate_ids


def test_model_cannot_indefinitely_defer_an_actionable_search_without_reason():
    decision = choose_decision(complete(), '帮我找找房源', inventory('primary'),
        proposal=AdvisorProposal(action='advise', advice='defer'), model_status='model')
    assert decision.action == 'recommend' and decision.candidate_ids
    assert 'UNJUSTIFIED_DEFERRAL_REJECTED' in decision.reason_codes

"""One composition boundary preserves unresolved source scope on every path."""
import pytest
from test_rental_owned_comparison import factual_tools

from api.domain.conversation_agent import AgentStep
from api.services.conversation_agent import bind_execution_evidence, validate_answer


def unresolved_tools():
    tools, _ = factual_tools()
    tools.message = '保持暂停，只比较刚才的两套房间条件和报价。'
    tools.search_paused = True
    tools.baseline_listing_ids = ()
    tools.historical_listing_ids = set()
    tools.source_consultation_refs = ()
    return tools


def test_unresolved_pair_becomes_valid_source_free_question_not_silent_pause():
    tools = unresolved_tools()
    before = (tools.state, dict(tools.observations), dict(tools.sources))
    answer = bind_execution_evidence(AgentStep(action='answer', reply='我会保持暂停。'),
        tools, search_paused=True)
    assert answer.intent == 'ask' and '请明确广告名称或序号' in answer.reply
    assert '找房仍暂停' in answer.reply
    assert not answer.listing_ids and not answer.citations and not answer.travel_references
    validate_answer(answer, tools)
    assert before == (tools.state, tools.observations, tools.sources)


@pytest.mark.parametrize('mode', ['ordinary_pause', 'reset', 'unapplied_receipt'])
def test_scope_question_does_not_erase_unrelated_pause_reset_or_update_failure(mode):
    tools = unresolved_tools()
    original = AgentStep(action='answer', reply='需求更正尚未应用；找房仍暂停。')
    if mode == 'ordinary_pause':
        tools.message = '保持暂停。'
    elif mode == 'reset':
        tools.context_reset = True
    else:
        tools.unresolved_update_receipt = original
    answer = bind_execution_evidence(original, tools, search_paused=True)
    assert answer.reply == original.reply


def test_scope_question_composes_current_budget_receipt_and_keeps_source_scope_unknown():
    from api.domain.preferences import PreferencePatch, apply_preference_patch
    tools = unresolved_tools()
    tools.message = '先暂停，预算500，只比较刚才两套的价格'
    tools.patch = PreferencePatch.model_validate({'base_revision': tools.state.revision, 'operations': [
        {'op': 'set', 'field': 'budget.max_monthly_sgd', 'value': 500,
         'strength': 'hard', 'evidence_text': '预算500', 'source_message_id': 'current'}]})
    tools.state = apply_preference_patch(tools.state, tools.patch,
        client_message_id='current', user_message=tools.message, proposed_profile=None, strict_proposal=True).state
    answer = bind_execution_evidence(AgentStep(action='answer', reply='先确认房源。'),
        tools, search_paused=True)
    assert '500' in answer.reply and '已记下' in answer.reply
    assert '请明确广告名称或序号' in answer.reply and '找房仍暂停' in answer.reply
    assert not answer.listing_ids and not answer.citations
    validate_answer(answer, tools)


def test_current_budget_and_soft_commute_receipt_retains_exact_user_goal_offsets():
    from api.domain.preferences import PreferencePatch, apply_preference_patch
    tools = unresolved_tools()
    tools.message = '保持暂停，预算500，通勤35分钟比较好但不是必须，只比较刚才两套'
    tools.patch = PreferencePatch.model_validate({'base_revision': tools.state.revision, 'operations': [
        {'op': 'set', 'field': 'budget.max_monthly_sgd', 'value': 500,
         'strength': 'hard', 'evidence_text': '预算500', 'source_message_id': 'current'},
        {'op': 'set', 'field': 'commute.max_minutes', 'value': 35,
         'strength': 'soft', 'evidence_text': '通勤35分钟比较好但不是必须', 'source_message_id': 'current'}]})
    tools.state = apply_preference_patch(tools.state, tools.patch,
        client_message_id='current', user_message=tools.message, proposed_profile=None, strict_proposal=True).state
    answer = bind_execution_evidence(AgentStep(action='answer', reply='先确认房源。'),
        tools, search_paused=True)
    assert '500' in answer.reply and '通勤偏好：35分钟' in answer.reply
    assert '请明确广告名称或序号' in answer.reply
    assert len(answer.travel_references) == 1
    ref = answer.travel_references[0]
    assert ref.kind == 'user_goal' and ref.minutes == 35
    assert answer.reply[ref.reply_start:ref.reply_end] == ref.text
    validate_answer(answer, tools)


def test_no_current_delta_does_not_claim_an_old_budget_was_just_saved():
    from api.domain.preferences import PreferencePatch
    tools = unresolved_tools()
    tools.patch = PreferencePatch(base_revision=tools.state.revision)
    answer = bind_execution_evidence(AgentStep(action='answer', reply='预算已保存。'),
        tools, search_paused=True)
    assert '已记下' not in answer.reply and '已保存' not in answer.reply
    assert '请明确广告名称或序号' in answer.reply


def test_removed_budget_receipt_does_not_republish_an_obsolete_value():
    from api.domain.preferences import PreferencePatch, apply_preference_patch
    tools = unresolved_tools()
    tools.message = '保持暂停，取消预算上限，只比较刚才两套'
    tools.patch = PreferencePatch.model_validate({'base_revision': tools.state.revision, 'operations': [
        {'op': 'remove', 'field': 'budget.max_monthly_sgd', 'evidence_text': '取消预算上限', 'source_message_id': 'current'}]})
    tools.state = apply_preference_patch(tools.state, tools.patch,
        client_message_id='current', user_message=tools.message, proposed_profile=None, strict_proposal=True).state
    answer = bind_execution_evidence(AgentStep(action='answer', reply='先确认房源。'),
        tools, search_paused=True)
    assert '需求调整已保存' in answer.reply and '900' not in answer.reply
    assert '请明确广告名称或序号' in answer.reply
    validate_answer(answer, tools)


def test_removed_commute_receipt_does_not_keep_stale_goal_references():
    from api.domain.preferences import (
        PreferencePatch,
        PreferenceValue,
        apply_preference_patch,
    )
    tools = unresolved_tools()
    tools.state = tools.state.model_copy(update={'values': (*tools.state.values,
        PreferenceValue(field='commute.max_minutes', value=35, strength='hard',
            source_message_id='prior', evidence_text='通勤必须35分钟内'))})
    tools.message = '保持暂停，取消原通勤上限，只比较刚才两套'
    tools.patch = PreferencePatch.model_validate({'base_revision': tools.state.revision, 'operations': [
        {'op': 'remove', 'field': 'commute.max_minutes', 'evidence_text': '取消原通勤上限', 'source_message_id': 'current'}]})
    tools.state = apply_preference_patch(tools.state, tools.patch,
        client_message_id='current', user_message=tools.message, proposed_profile=None, strict_proposal=True).state
    answer = bind_execution_evidence(AgentStep(action='answer', reply='先确认房源。'), tools, search_paused=True)
    assert '需求调整已保存' in answer.reply and '35' not in answer.reply
    assert not answer.travel_references and '请明确广告名称或序号' in answer.reply
    validate_answer(answer, tools)

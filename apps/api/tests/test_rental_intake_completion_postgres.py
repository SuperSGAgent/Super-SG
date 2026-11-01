"""Leased orchestration: an accepted intake delta is not a market conclusion."""
import json
from uuid import uuid4

import pytest
import test_conversation_agent_postgres as base
from sqlalchemy import select

from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.persistence.models import RentalWorkflowEvent


@pytest.fixture(scope="module")
def postgres_engine():
    yield from base.postgres_engine.__wrapped__()


@pytest.fixture
def agent(postgres_engine, monkeypatch):
    return base.agent.__wrapped__(postgres_engine, monkeypatch)


def proposal(field, value, quote, **kwargs):
    return {'action': 'tools', 'calls': [{'tool': 'preferences.propose',
        'operations': [{'f': field, 'v': value, 's': 'hard', 'q': quote}], **kwargs}]}


def body(agent, message, revision=0, **kwargs):
    response = base.post(agent, message, revision, **kwargs)
    assert response.status_code == 200, response.text
    return response.json()


def test_numeric_budget_after_rejected_old_destination_is_bounded_after_review(agent):
    # Retained original failure shape: an old NUS literal cannot be saved from
    # numeric 500; a later budget-only correction is independently valid.
    agent.actions.append({'action': 'answer', 'intent': 'ask', 'reply': '每月预算多少？'})
    first = body(agent, '我是 NUS 学生，想找合租')
    agent.actions.extend([
        {'action': 'tools', 'calls': [{'tool': 'preferences.propose', 'operations': [
            {'f': 'destination.school', 'v': 'NUS', 's': 'hard', 'q': '500'},
            {'f': 'budget.max_monthly_sgd', 'v': 500, 's': 'hard', 'q': '500'}]}]},
        proposal('budget.max_monthly_sgd', 500, '500'),
        {'action': 'answer', 'intent': 'ask', 'reply':
            '每月上限500新币。这个预算找独立卧室通常较紧，你能接受与别人同住一间卧室吗？'},
    ])
    message_id = uuid4().hex
    result = body(agent, '500', first['preference_revision'], message_id=message_id)
    assert not result['conversation_agent']['final_answer_valid']  # rejected destination proposal remains unproven
    assert result['conversation_agent']['model_calls'] == 4  # ordinary final review remains
    # This mock review repeats the unsupported draft exactly; the post-review
    # business projection, not a claimed model correction, removes it.
    assert result['conversation_agent']['review_status'] == 'unchanged'
    assert agent.calls[-1]['schema_name'] == 'rental_agent_answer_review'
    assert result['conversation_agent']['tool_calls'] == 1
    assert 'TOOL.INVALID_TYPED_PROPOSAL' in result['conversation_agent']['errors']
    values = {v['field']: v['value'] for v in result['preference_state']['values']}
    assert values == {'budget.max_monthly_sgd': 500}
    assert '500' in result['reply'] and '几个人入住' in result['reply']
    assert all(word not in result['reply'] for word in ['预算较紧', '通常较紧', '同住一间卧室', '床位', 'NUS'])
    assert result['recommendation'] is None and not result['conversation_agent']['citations']
    with agent.factory() as session:
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == result['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.requirement_update_closure'))
        assert event.payload['rejected_values_never_adopted']
        assert event.payload['unresolved_targets'] == [{'field': 'destination.school', 'action': 'set'}]
    calls = len(agent.calls)
    replay = body(agent, '500', first['preference_revision'], message_id=message_id)
    assert replay['replayed'] and replay['reply'] == result['reply'] and len(agent.calls) == calls


def test_normal_introduction_budget_then_party_is_progress_not_substitution(agent):
    agent.actions.extend([proposal('destination.school', 'NUS', 'NUS'),
        {'action': 'answer', 'reply': '先考虑周边地区，预算低可以租床位。'}])
    first = body(agent, '我是 NUS 学生，想找合租')
    assert '每月租金预算' in first['reply'] and '床位' not in first['reply']
    agent.actions.extend([proposal('household.occupants', 1, '一个人'),
        {'action': 'answer', 'reply': '还是先考虑床位。'}])
    second = body(agent, '一个人', first['preference_revision'])
    assert '每月租金预算' in second['reply'] and '床位' not in second['reply']


@pytest.mark.parametrize('message,quote,reply', [
    ('预算500，先解释月租和押金的区别？', '先解释月租和押金的区别？', '月租是租金，押金是担保款。'),
    ('预算500，假设以后两个人入住会怎样？', '假设以后两个人入住会怎样？', '假设两人入住，需要另查两人报价；现在不改人数。'),
    ('预算500，先看看广告原文', None, '只看广告原文，不做个人匹配。'),
    ('预算500，解释之前广告的原文', None, '需要明确之前哪条广告，才能核对原文。'),
])
def test_current_response_or_source_purpose_is_preserved(agent, message, quote, reply):
    kwargs = {'response_request_quote': quote} if quote else {}
    agent.actions.extend([proposal('budget.max_monthly_sgd', 500, '预算500', **kwargs),
        {'action': 'answer', 'reply': reply}])
    result = body(agent, message)
    assert result['reply'] == reply
    assert result['conversation_agent']['final_answer_valid']
    assert result['preference_state']['values'][0]['value'] == 500


@pytest.mark.parametrize('message', ['预算500，暂停找房', '预算500，只保存'])
def test_pause_save_only_is_not_a_new_questionnaire(agent, message):
    agent.actions.extend([proposal('budget.max_monthly_sgd', 500, '预算500'),
        {'action': 'answer', 'reply': '预算已保存，找房仍暂停。'}])
    result = body(agent, message)
    assert '暂停' in result['reply'] and '几个人' not in result['reply']


def test_factual_budget_question_without_accepted_delta_is_not_intake(agent):
    reply = '这只是预算概念解释，没有保存或更改你的预算。'
    agent.actions.append({'action': 'answer', 'reply': reply})
    result = body(agent, '预算是什么意思？假设500，不是修改需求。')
    assert result['reply'] == reply and not result['preference_state']['values']


def test_receipt_recovery_uses_same_intake_completion_without_new_calls(agent):
    agent.actions.extend([proposal('budget.max_monthly_sgd', 500, '预算500'),
        LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    result = body(agent, '预算500')
    assert result['fallback_used']
    assert result['conversation_agent']['model_calls'] <= 4
    assert '500' in result['reply'] and '几个人入住' in result['reply']
    assert result['preference_state']['values'][0]['value'] == 500


def test_rejected_proposal_alone_never_claims_an_intake_save(agent):
    agent.actions.extend([proposal('destination.school', 'NUS', 'NUS'),
        {'action': 'answer', 'reply': '未应用上条提议。'}])
    result = body(agent, '500')
    assert not result['preference_state']['values']
    assert '已记下' not in result['reply'] and '几个人入住' not in result['reply']


def test_partially_accepted_turn_keeps_unapplied_obligation_truthful(agent):
    rejected = LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
        generation=GenerationResult(content=json.dumps({'action': 'tools', 'calls': [
            {'tool': 'preferences.propose', 'occupants': 2}, {'tool': 'listings.search'}]}),
            model='mock-intake', usage=GenerationUsage(input_tokens=10, output_tokens=10, total_tokens=20)))
    agent.actions.extend([proposal('budget.max_monthly_sgd', 500, '预算500'), rejected,
        {'action': 'answer', 'reply': '需求已保存。'}])
    result = body(agent, '预算500，两个人')
    values = {v['field']: v['value'] for v in result['preference_state']['values']}
    assert values == {'budget.max_monthly_sgd': 500}
    assert result['fallback_used'] and not result['conversation_agent']['final_answer_valid']
    assert '另有修改尚未应用' in result['reply'] and '已通过验证的条件' in result['reply']
    assert '几个人入住' not in result['reply']
    assert 'RENTAL.REQUIREMENT_UPDATE_NOT_APPLIED' in result['conversation_agent']['errors']


@pytest.mark.parametrize('message,quote', [
    ('预算500', '预算500'),
    ('预算500，广告写先解释押金', '先解释押金'),
    ('预算500，广告写：押金是什么？', '广告写：押金是什么？'),
    ('预算500，广告写：押金是什么？', '押金是什么？'),
    ('预算500，朋友说押金是什么？', '朋友说押金是什么？'),
    ('预算500，“先解释押金”只是举例', '先解释押金'),
    ('预算500，如果以后有空，先解释押金', '先解释押金'),
])
def test_nonactual_response_quote_cannot_bypass_intake_or_discard_valid_budget(agent, message, quote):
    agent.actions.extend([
        proposal('budget.max_monthly_sgd', 500, '预算500', response_request_quote=quote),
        {'action': 'answer', 'reply': '预算500一般只能租床位，要不要换床位？'},
    ])
    result = body(agent, message)
    assert result['conversation_agent']['final_answer_valid']
    assert not result['conversation_agent']['errors']
    assert result['conversation_agent']['model_calls'] == 3
    assert '几个人入住' in result['reply'] and '床位' not in result['reply']
    assert result['preference_state']['values'][0]['value'] == 500
    assert result['conversation_agent']['tool_calls'] == 1
    with agent.factory() as session:
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == result['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.response_purpose_rejected'))
        assert event.payload['independently_validated_delta_retained']
        assert not event.payload['permission_granted'] and not event.payload['response_requested']


@pytest.mark.parametrize('author_timeout', [False, True])
def test_pause_with_budget_and_only_current_source_comparison_preserves_all_purposes(agent, author_timeout, monkeypatch):
    from rental_chat_test_support import USER_ID

    from api.persistence.models import RentalWorkflowToolRun
    from api.services.conversation_context import load_conversation_context
    final_failures = []
    if author_timeout:
        from api.routes import rental_chat
        runtime = rental_chat.AgentRuntime
        class TimeoutFinalAuthor(runtime):
            def generate_structured(self, **kwargs):
                if kwargs.get('schema_name') == 'rental_agent_answer_review' or kwargs.get('prompt_role') == 'rental_answer_review':
                    final_failures.append(kwargs.get('schema_name'))
                    raise LLMRuntimeError(LLMErrorCode.TIMEOUT)
                return super().generate_structured(**kwargs)
        monkeypatch.setattr(rental_chat, 'AgentRuntime', TimeoutFinalAuthor)
    message = '先暂停，预算500，只比较刚才两套的价格'
    reply = '预算已保存；请确认刚才哪两套广告，才能核对价格。'
    agent.actions.extend([
        proposal('budget.max_monthly_sgd', 500, '预算500',
            response_request_quote='只比较刚才两套的价格'),
        {'action': 'answer', 'reply': reply},
    ])
    message_id = uuid4().hex
    result = body(agent, message, message_id=message_id)
    # Assert completed purposes, not byte equality with the model's seeded
    # sentence: the canonical scope question must retain the typed save receipt.
    if author_timeout:
        assert final_failures and 'LLM.TIMEOUT' in result['conversation_agent']['errors']
    else:
        assert not result['conversation_agent']['errors']
    assert '500' in result['reply'] and '已记下' in result['reply']
    assert '请明确广告名称或序号' in result['reply']
    assert not result['recommendation'] and not (result.get('advisor') or {}).get('candidate_ids')
    assert result['conversation_agent']['tool_calls'] == 1
    assert result['preference_state']['values'][0]['value'] == 500
    assert '几个人' not in result['reply'] and result['recommendation'] is None
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
        actual_tools = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == result['workflow_run_id'])))
        assert not any(t.tool_name in {'listings.search', 'listings.detail', 'commute.check', 'commute.compare'} for t in actual_tools)
    calls = len(agent.calls)
    replay = body(agent, message, message_id=message_id)
    assert replay['replayed'] and replay['reply'] == result['reply']
    assert len(agent.calls) == calls


def test_valid_response_request_does_not_save_invalid_business_proposal(agent):
    agent.actions.extend([
        proposal('destination.school', 'NUS', '预算500', response_request_quote='先解释押金'),
        {'action': 'answer', 'reply': '押金是担保款，这次没有保存找房修改。'},
    ])
    result = body(agent, '预算500，先解释押金')
    assert not result['preference_state']['values']
    assert 'TOOL.INVALID_TYPED_PROPOSAL' in result['conversation_agent']['errors']
    assert '已记下' not in result['reply'] and result['conversation_agent']['tool_calls'] == 0


@pytest.mark.parametrize('business_valid', [True, False])
@pytest.mark.parametrize('failure', ['producer', 'validator'])
def test_optional_intake_projection_failure_preserves_prior_answer_and_business_authority(
        agent, monkeypatch, business_valid, failure):
    from api.domain.conversation_agent import AgentStep
    from api.services import rental_completion

    def failing_projection(*args, **kwargs):
        if failure == 'producer':
            raise ValueError('injected optional renderer failure')
        return AgentStep(action='answer', reply='房源通勤需要99分钟。')

    monkeypatch.setattr(rental_completion, 'complete_intake_answer', failing_projection)
    reply = '已保留通过验证的预算，实际房源还需要核实。' if business_valid else '这次修改未保存。'
    agent.actions.extend([
        proposal('budget.max_monthly_sgd', 500, '预算500') if business_valid else
            proposal('destination.school', 'NUS', '预算500'),
        {'action': 'answer', 'reply': reply},
    ])
    message_id = uuid4().hex
    result = body(agent, '预算500', message_id=message_id)
    if business_valid:
        assert result['reply'] == reply
    else:
        assert '本轮修改尚未保存' in result['reply']
    assert '99分钟' not in result['reply']
    values = {v['field']: v['value'] for v in result['preference_state']['values']}
    assert values == ({'budget.max_monthly_sgd': 500} if business_valid else {})
    assert result['conversation_agent']['final_answer_valid'] is business_valid
    assert result['conversation_agent']['model_calls'] == 3
    with agent.factory() as session:
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == result['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.intake_progress_projection_failed'))
        assert event.payload['prior_answer_retained']
        assert not event.payload['unchecked_projection_delivered']
        if failure == 'validator':
            assert event.payload['validation_code'] == 'ANSWER.UNSUPPORTED_TRAVEL_MEASUREMENT'
    calls = len(agent.calls)
    replay = body(agent, '预算500', message_id=message_id)
    assert replay['replayed'] and replay['reply'] == result['reply'] and len(agent.calls) == calls

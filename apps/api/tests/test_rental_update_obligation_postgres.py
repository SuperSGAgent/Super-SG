"""Leased accepted-state closure cannot be rewritten by final-review prose."""
import json
from uuid import uuid4

import pytest
import test_conversation_agent_postgres as base
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_rental_constraint_fidelity import preference

from api.domain.conversation_agent import AgentStep
from api.domain.preferences import PreferenceState
from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.persistence.models import RentalWorkflowEvent, UserTask
from api.routes import rental_chat
from api.services.conversation_context import load_conversation_context


@pytest.fixture(scope='module')
def postgres_engine():
    yield from base.postgres_engine.__wrapped__()


@pytest.fixture
def agent(postgres_engine, monkeypatch):
    return base.agent.__wrapped__(postgres_engine, monkeypatch)


MESSAGE = '只保存，实际一个人入住，需要做饭，不接受与屋主同住，预算最多1400'
TARGETS = {'household.occupants', 'cooking.required', 'landlord_resident.accepted'}


def rejected(*, fields=None):
    payload = {'tool': 'preferences.propose', **(fields or {
        'occupants': 1, 'cooking_required': True, 'landlord_cohabitation_accepted': False}),
        'save_only_quote': '只保存'}
    return LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
        generation=GenerationResult(content=json.dumps({'action': 'tools', 'calls': [payload]}),
            model='mock-rejected', usage=GenerationUsage(input_tokens=10, output_tokens=10, total_tokens=20)))


def seed(agent):
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = PreferenceState(values=tuple(preference(field, value) for field, value in [
            ('budget.max_monthly_sgd', 1500), ('household.occupants', 2),
            ('cooking.required', False), ('landlord_resident.accepted', True)])).model_dump(mode='json')


def proposal(*fields, reset=False):
    values = {
        'household.occupants': (1, '一个人入住'),
        'cooking.required': (True, '需要做饭'),
        'landlord_resident.accepted': (False, '不接受与屋主同住'),
        'budget.max_monthly_sgd': (1400, '预算最多1400'),
    }
    return {'action': 'tools', 'calls': [{'tool': 'preferences.propose',
        **({'reset_search': True, 'reset_quote': '重新开始'} if reset else {}),
        'operations': [{'f': field, 'v': values[field][0], 's': 'hard', 'q': values[field][1]} for field in fields]}]}


def post(agent, message=MESSAGE, *, message_id=None):
    response = base.post(agent, message, message_id=message_id)
    assert response.status_code == 200, response.text
    return response.json()


def false_reviewer(monkeypatch):
    original = rental_chat.AgentRuntime
    class Runtime(original):
        def generate_structured(self, **kwargs):
            result = super().generate_structured(**kwargs)
            if kwargs.get('schema_name') == 'rental_agent_answer_review':
                result.value = AgentStep(action='answer', reply='已保存：一人入住、需要做饭、不与屋主同住。')
            return result
    monkeypatch.setattr(rental_chat, 'AgentRuntime', Runtime)


def closure(agent, result):
    with agent.factory() as session:
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == result['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.requirement_update_closure'))
        return event.payload


def test_two_malformed_save_only_actions_cannot_become_saved_in_review(agent, monkeypatch):
    seed(agent)
    false_reviewer(monkeypatch)
    agent.actions.extend([rejected(), rejected(), {'action': 'answer', 'reply': '本轮修改未保存。'}])
    mid = uuid4().hex
    result = post(agent, message_id=mid)
    assert not result['conversation_agent']['final_answer_valid']
    assert result['conversation_agent']['tool_calls'] == 0
    assert '本轮修改尚未保存' in result['reply'] and '已保存：一人' not in result['reply']
    assert {v['field']: v['value'] for v in result['preference_state']['values']}['household.occupants'] == 2
    assert {item['field'] for item in closure(agent, result)['unresolved_targets']} == TARGETS
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert context.pending_input.source_message_id == mid and context.pending_input.message == MESSAGE
    calls = len(agent.calls)
    assert base.post(agent, MESSAGE, message_id=mid).json()['replayed'] and len(agent.calls) == calls


@pytest.mark.parametrize('retry', [(), ('budget.max_monthly_sgd',), ('household.occupants',)])
def test_empty_unrelated_or_partial_retry_does_not_clear_siblings(agent, monkeypatch, retry):
    seed(agent)
    false_reviewer(monkeypatch)
    agent.actions.extend([rejected(), proposal(*retry), {'action': 'answer', 'reply': '本轮未完成。'}])
    mid = uuid4().hex
    result = post(agent, message_id=mid)
    unresolved = {item['field'] for item in closure(agent, result)['unresolved_targets']}
    assert unresolved == TARGETS - set(retry)
    assert not result['conversation_agent']['final_answer_valid'] and result['ready'] is False
    assert '已保存：一人' not in result['reply'] and result['recommendation'] is None
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert context.pending_input.source_message_id == mid


def test_full_validated_retry_closes_targets_and_canonical_receipt_replaces_review(agent, monkeypatch):
    seed(agent)
    false_reviewer(monkeypatch)
    agent.actions.extend([rejected(), proposal(*sorted(TARGETS)), {'action': 'answer', 'reply': '已处理。'}])
    result = post(agent)
    assert closure(agent, result)['complete'] and not closure(agent, result)['unresolved_targets']
    assert result['conversation_agent']['final_answer_valid']
    values = {v['field']: v['value'] for v in result['preference_state']['values']}
    assert values['household.occupants'] == 1 and values['cooking.required'] is True
    assert values['landlord_resident.accepted'] is False
    assert '已记下' in result['reply'] and '找房仍暂停' in result['reply']


def test_current_literal_noop_is_validated_but_does_not_claim_a_new_save(agent):
    seed(agent)
    agent.actions.extend([rejected(fields={'budget_ceiling_sgd': 1500}),
        {'action': 'tools', 'calls': [{'tool': 'preferences.propose', 'operations': [
            {'f': 'budget.max_monthly_sgd', 'v': 1500, 's': 'hard', 'q': '预算最多1500'}]}]},
        {'action': 'answer', 'reply': '新预算已保存。'}])
    result = post(agent, '只保存，预算最多1500')
    assert closure(agent, result)['complete']
    assert '原有需求保持不变' in result['reply'] and '新预算已保存' not in result['reply']


def test_valid_reset_does_not_discharge_an_unrelated_rejected_set(agent):
    seed(agent)
    agent.actions.extend([rejected(fields={'cooking_required': True}), proposal(reset=True),
        {'action': 'answer', 'reply': '重置并修改做饭需求已完成。'}])
    result = post(agent, '重新开始，只保存，需要做饭')
    assert not closure(agent, result)['complete']
    assert '本轮另有修改尚未应用' in result['reply']
    assert not result['preference_state']['values']


def test_malformed_place_action_does_not_manufacture_business_targets(agent):
    failure = LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
        generation=GenerationResult(content=json.dumps({'action': 'tools', 'calls': [
            {'tool': 'places.lookup', 'query': 'NUS'}]}), model='mock-factual', usage=GenerationUsage()))
    agent.actions.extend([failure, {'action': 'answer', 'reply': 'NUS是新加坡国立大学。'}])
    result = post(agent, 'NUS是什么意思？不修改需求。')
    assert closure(agent, result)['complete'] and result['conversation_agent']['final_answer_valid']
    assert not result['preference_state']['values']


def test_real_unapplied_update_is_not_completed_by_unrelated_place_lookup(agent, monkeypatch):
    from test_rental_intake_protocol_postgres import install_read_only_fakes
    seed(agent)
    install_read_only_fakes(monkeypatch)
    false_reviewer(monkeypatch)
    agent.actions.extend([rejected(),
        {'action': 'tools', 'calls': [{'tool': 'places.lookup', 'query': 'NUS'}]},
        {'action': 'answer', 'reply': '已查询地点，但修改尚未保存。'}])
    result = post(agent, MESSAGE + '，请查询NUS在哪里')
    assert not closure(agent, result)['complete']
    assert result['conversation_agent']['final_answer_valid']
    assert '没有核实到 NUS 的具体位置' in result['reply']
    assert '本轮修改尚未保存' in result['reply'] and '已保存：一人' not in result['reply']


def test_independent_owned_source_facts_keep_unsaved_disclosure(agent, monkeypatch):
    from test_advisor_ranking import inventory
    from test_progressive_recommendations import _listing

    from api.services import conversation_tools
    row = _listing(eligibility='needs_confirmation', rent=1200).model_copy(update={
        'title': 'Alpha House', 'description': '小房600/月，水电网另计。'})
    def source_inventory(session, request, **kwargs):
        from api.services.search import _projection_metadata
        return inventory(row).model_copy(update={'projection': _projection_metadata(session)})
    monkeypatch.setattr(conversation_tools, 'search_listings', source_inventory)
    agent.actions.extend([
        {'action': 'tools', 'calls': [{'tool': 'listings.search'}]},
        {'action': 'answer', 'intent': 'preview', 'reply': '仅为原始广告示例，不是个人推荐。',
            'listing_ids': [str(row.listing_id)], 'citations': ['source-1']},
    ])
    first = base.post(agent, '先看看现有广告原文，不当作适合我的推荐。').json()
    agent.actions.extend([rejected(fields={'occupants': 2}),
        {'action': 'tools', 'calls': [{'tool': 'listings.detail', 'listing_id': str(row.listing_id)}]},
    ])
    response = base.post(agent, '暂停，只核对第一套广告原文，入住人数改成两个人',
        revision=first['preference_revision'])
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['conversation_agent']['final_answer_valid']
    assert '小房600/月' in result['reply'] and '本轮修改尚未保存' in result['reply']
    assert '仅核对广告报价与限制' in result['reply'] and not result['preference_state']['values']
    assert not closure(agent, result)['complete']


def test_registered_identity_fact_and_unsaved_update_are_independently_truthful(agent, monkeypatch):
    seed(agent)
    false_reviewer(monkeypatch)
    agent.actions.extend([rejected(fields={'school': 'SIT Punggol'}),
        {'action': 'answer', 'reply': '学校修改未保存。'}])
    message = '在SIT的榜鹅校区上学，另问NUS是什么学校'
    mid = uuid4().hex
    result = post(agent, message, message_id=mid)
    assert result['conversation_agent']['final_answer_valid']
    assert '新加坡国立大学' in result['reply'] and 'national university of singapore' in result['reply']
    assert '本轮修改尚未保存' in result['reply'] and '已保存：一人' not in result['reply']
    assert not closure(agent, result)['complete']
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert context.pending_input.source_message_id == mid


def test_current_verified_lookup_address_and_unsaved_update_are_both_delivered(agent, monkeypatch):
    from datetime import UTC, datetime

    from api.domain.conversation_agent import LookupPlace
    from api.enrichment.domain import AddressResolution
    from api.services.conversation_tools import ConversationTools
    seed(agent)
    false_reviewer(monkeypatch)
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        if isinstance(call, LookupPlace):
            resolution = AddressResolution(query_text=call.query, standardized_address='1 SYNTHETIC ROAD',
                latitude=1.3, longitude=103.8, precision='building', ambiguous=False,
                provider_version='common-elastic-v2')
            return {'status': 'succeeded', 'query': call.query,
                'resolution': resolution.model_dump(mode='json'), 'observed_at': datetime.now(UTC).isoformat()}
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    agent.actions.extend([rejected(),
        {'action': 'tools', 'calls': [{'tool': 'places.lookup', 'query': '学校大楼'}]},
        {'action': 'answer', 'reply': '位置已经查询，但修改没有保存。'}])
    result = post(agent, MESSAGE + '，另问学校大楼在哪里')
    assert result['conversation_agent']['final_answer_valid']
    assert '1 SYNTHETIC ROAD' in result['reply'] and '公共参考地址' in result['reply']
    assert '本轮修改尚未保存' in result['reply'] and '已保存：一人' not in result['reply']
    assert not closure(agent, result)['complete']


@pytest.mark.parametrize('calls', [
    [{'tool': 'preferences.propose', 'clear_fields': 'household.occupants'}],
    [{'tool': 'preferences.propose', 'acknowledgements': {'f': 'household.occupants'}}],
    'preferences.propose',
])
def test_malformed_business_collection_shape_cannot_authorize_review_saved_claim(agent, monkeypatch, calls):
    seed(agent)
    false_reviewer(monkeypatch)
    failure = LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
        generation=GenerationResult(content=json.dumps({'action': 'tools', 'calls': calls}),
            model='mock-malformed-shape', usage=GenerationUsage()))
    agent.actions.extend([failure, failure, {'action': 'answer', 'reply': '修改没有保存。'}])
    result = post(agent)
    assert not result['conversation_agent']['final_answer_valid']
    assert '本轮修改尚未保存' in result['reply'] and '已保存：一人' not in result['reply']
    assert closure(agent, result)['unresolved_targets'] == [{'field': 'unknown', 'action': 'unknown'}]
    assert result['conversation_agent']['tool_calls'] == 0


def test_opaque_model_proposal_does_not_block_current_response_only_registered_fact(agent, monkeypatch):
    false_reviewer(monkeypatch)
    failure = LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
        generation=GenerationResult(content=json.dumps({'action': 'tools', 'calls': [
            {'tool': 'preferences.propose', 'clear_fields': 'invalid-scalar'}]}),
            model='mock-malformed-shape', usage=GenerationUsage()))
    agent.actions.extend([failure, {'action': 'answer', 'reply': 'NUS是新加坡国立大学。'}])
    result = post(agent, 'NUS是什么学校？')
    assert result['conversation_agent']['final_answer_valid']
    assert '新加坡国立大学' in result['reply'] and '已保存：一人' not in result['reply']
    assert not result['preference_state']['values'] and not closure(agent, result)['business_input_pending']
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).pending_input is None

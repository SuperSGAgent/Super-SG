"""Current strict-writer changes survive a missing source selector, not its authority."""
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import events_for
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal
from test_task_rejection_v2_postgres import real_runtime

from api.domain.conversation_agent import UpdatePreferences
from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.services.conversation_context import load_conversation_context
from api.services.conversation_tools import ConversationTools


def test_current_needs_commit_without_inventing_needs_goal_or_unbound_sources(agent, monkeypatch):  # noqa: F811
    real_runtime(agent, monkeypatch)
    message = '月租总上限1200，实际夫妻两个人入住。暂停新搜索和路线。按新总额重排刚才两处。'
    purpose = proposal('按新总额重排刚才两处', 'owned_comparison')
    purpose.update(control='pause', control_quote='暂停新搜索和路线')
    calls = []
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        assert isinstance(call, UpdatePreferences), 'Unbound source goal grants no reads'
        calls.append(call.tool)
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    agent.actions.append({'task_context': purpose, 'changes': {
        'budget_ceiling_sgd': 1200, 'occupants': 2,
        'evidence_clauses': {'budget_ceiling_sgd': 0, 'occupants': 1}}, 'reply': ''})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == 1 and calls == ['preferences.propose']
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    assert values['budget.max_monthly_sgd'] == 1200 and values['household.occupants'] == 2
    assert 'TASK.SOURCE_SCOPE_NOT_BOUND' in body['conversation_agent']['errors']
    assert 'TASK_COMPLETE' not in body['advisor']['reason_codes']
    assert '1200' in body['reply'] and '暂时不能对它们作具体比较' in body['reply']
    events = events_for(agent, body)
    state = [e.payload['state'] for e in events if e.event_type == 'agent.rental_task_checkpoint'][-1]
    assert state['purpose'] is None and state['search_paused']
    assert state['unresolved_goal_obligations'][0]['goal']['kind'] == 'owned_comparison'
    assert not state['unresolved_goal_obligations'][0]['goal']['listing_ids']
    assert not state['update_obligation']['unresolved'] and state['update_obligation']['accepted']
    assert not body['advisor']['candidate_ids']
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['preference_state'] == body['preference_state']
    assert len(agent.calls) == 1 and calls == ['preferences.propose']


@pytest.mark.parametrize('message,quote,control', [
    ('广告写“月租1200”。按新总额重排刚才两处。', '按新总额重排刚才两处', 'unchanged'),
    ('如果月租上限1200就好了。按新总额重排刚才两处。', '按新总额重排刚才两处', 'unchanged'),
    ('月租上限1200。继续新搜索和路线，按新总额重排刚才两处。', '按新总额重排刚才两处', 'resume'),
])
def test_unowned_need_or_positive_control_does_not_gain_partial_authority(agent, monkeypatch, message, quote, control):  # noqa: F811
    real_runtime(agent, monkeypatch)
    purpose = proposal(quote, 'owned_comparison')
    if control == 'resume':
        purpose.update(control='resume', control_quote='继续新搜索和路线')
    agent.actions.extend([{'task_context': purpose, 'changes': {
        'budget_ceiling_sgd': 1200, 'evidence_clauses': {'budget_ceiling_sgd': 0}}, 'reply': ''},
        LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    response = post(agent, message)
    assert response.status_code == 200, response.text
    body = response.json()
    assert not body['preference_state']['values']
    assert body['conversation_agent']['tool_calls'] == 0
    assert 'TASK_COMPLETE' not in body['advisor']['reason_codes']


def test_money_party_dependency_group_is_atomic_when_people_evidence_is_wrong(agent, monkeypatch):  # noqa: F811
    real_runtime(agent, monkeypatch)
    message = '月租上限1200。按新总额重排刚才两处。'
    purpose = proposal('按新总额重排刚才两处', 'owned_comparison')
    agent.actions.extend([{'task_context': purpose, 'changes': {
        'budget_ceiling_sgd': 1200, 'occupants': 2,
        'evidence_clauses': {'budget_ceiling_sgd': 0, 'occupants': 0}}, 'reply': ''},
        LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    response = post(agent, message)
    assert response.status_code == 200, response.text
    body = response.json()
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    assert values == {}
    assert not body['advisor']['candidate_ids']
    proof = next(e.payload for e in events_for(agent, body) if e.event_type == 'agent.task_completion')
    assert proof['status'] != 'delivered' and 'unapplied_current_requirement_targets' in proof['missing']


def test_independent_budget_saves_but_rejected_cooking_group_remains_visibly_unsaved(agent, monkeypatch):  # noqa: F811
    real_runtime(agent, monkeypatch)
    message = '月租上限1200。按新总额重排刚才两处。'
    purpose = proposal('按新总额重排刚才两处', 'owned_comparison')
    agent.actions.extend([{'task_context': purpose, 'changes': {
        'budget_ceiling_sgd': 1200, 'cooking_required': True,
        'evidence_clauses': {'budget_ceiling_sgd': 0, 'cooking_required': 0}}, 'reply': ''},
        LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    response = post(agent, message)
    assert response.status_code == 200, response.text
    body = response.json()
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    assert values == {'budget.max_monthly_sgd': 1200}
    assert '1200' in body['reply'] and '部分需求调整未保存' in body['reply']
    assert not body['advisor']['candidate_ids']
    proof = next(e.payload for e in events_for(agent, body) if e.event_type == 'agent.task_completion')
    assert proof['status'] == 'partial' and 'unapplied_current_requirement_targets' in proof['missing']

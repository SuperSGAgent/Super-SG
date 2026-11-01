"""Owned couple role is rebuilt from persisted history, never inferred fields."""
from uuid import uuid4

import pytest
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_owned_couple_actor import PRIOR
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.llm.contracts import LLMErrorCode, LLMRuntimeError


@pytest.mark.parametrize('source_prefix', ['', '中介说：', '不是'])
def test_saved_history_rebuilds_actual_group_but_never_reported_or_denied_role(agent, monkeypatch, source_prefix):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    prior = source_prefix + PRIOR
    # Negative prefixes must not become a needs goal either. This neutral
    # independent current question is not authority for the quoted role.
    prior += '先问他们每月房租预算上限。'
    agent.actions.append({'task_context': proposal('先问他们每月房租预算上限', 'needs'),
        'reply': '他们每月房租预算上限是多少？'})
    first = post(agent, prior)
    assert first.status_code == 200, first.text
    assert first.json()['preference_state']['values'] == []
    message = '他们能和屋主住、共用浴室。'
    agent.actions.append({'task_context': proposal(message[:-1], 'needs'), 'changes': {
        'landlord_cohabitation_accepted': True, 'private_bathroom_required': False,
        'evidence_clauses': {'landlord_cohabitation_accepted': 0, 'private_bathroom_required': 0}}, 'reply': ''})
    if source_prefix:
        agent.actions.append(LLMRuntimeError(LLMErrorCode.TIMEOUT))
    mid = uuid4().hex
    response = post(agent, message, revision=first.json()['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    assert values == ({} if source_prefix else {
        'landlord_resident.accepted': True, 'private_bathroom.required': False})
    for value in body['preference_state']['values']:
        assert value['source_message_id'] == mid
        assert message[slice(*value['evidence_span'])] == value['evidence_text']
    calls = len(agent.calls)
    replay = post(agent, message, revision=first.json()['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['preference_state'] == body['preference_state'] and len(agent.calls) == calls


def test_persisted_actual_couple_can_keep_shared_bath_acceptance_and_soft_bonus(agent, monkeypatch):  # noqa: F811
    from api.domain.conversation_agent import source_clauses
    qualified_runtime(agent, monkeypatch)
    prior = PRIOR + '先问他们每月房租预算上限。'
    agent.actions.append({'task_context': proposal('先问他们每月房租预算上限', 'needs'),
        'reply': '他们每月房租预算上限是多少？'})
    first = post(agent, prior)
    assert first.status_code == 200, first.text
    message = '他们确认：表姐和先生是马来西亚华人夫妻，两人独用同一间。我是男帮忙者，不入住。他们能和屋主住、共用浴室；独卫有更好，但不是必须。'
    clauses = source_clauses(message)
    agent.actions.append({'task_context': proposal('他们能和屋主住、共用浴室', 'needs'), 'changes': {
        'landlord_cohabitation_accepted': True, 'private_bathroom_required': True,
        'soft_fields': ['private_bathroom_required'], 'evidence_clauses': {
            'landlord_cohabitation_accepted': clauses.index('他们能和屋主住、共用浴室'),
            'private_bathroom_required': clauses.index('独卫有更好')}}, 'reply': ''})
    mid = uuid4().hex
    response = post(agent, message, revision=first.json()['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    values = {v['field']: v for v in body['preference_state']['values']}
    assert set(values) == {'landlord_resident.accepted', 'private_bathroom.required'}
    assert values['private_bathroom.required']['value'] is True
    assert values['private_bathroom.required']['strength'] == 'soft'
    assert values['private_bathroom.required']['evidence_text'] == '独卫有更好，但不是必须'
    calls = len(agent.calls)
    replay = post(agent, message, revision=first.json()['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed'] and len(agent.calls) == calls


@pytest.mark.parametrize('cancellation', ['独卫不再是我的条件', '请清除独卫这个条件', '请取消独卫要求'])
def test_later_actual_cancellation_cannot_save_an_earlier_soft_bonus(agent, monkeypatch, cancellation):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    message = '我可以共用浴室；独卫有更好，但不是必须；' + cancellation + '。'
    agent.actions.extend([{'task_context': proposal('我可以共用浴室', 'needs'), 'changes': {
        'private_bathroom_required': True, 'soft_fields': ['private_bathroom_required'],
        'evidence_clauses': {'private_bathroom_required': 1}}, 'reply': ''},
        LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    response = post(agent, message)
    assert response.status_code == 200, response.text
    assert response.json()['preference_state']['values'] == []
    assert response.json()['conversation_agent']['tool_calls'] == 0

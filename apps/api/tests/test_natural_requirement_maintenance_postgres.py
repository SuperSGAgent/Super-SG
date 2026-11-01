"""Persist/reload/replay repaired natural grammar; scripted model, not live UAT."""
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_directive_envelope_controls_postgres import deny
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.domain.conversation_agent import source_clauses
from api.services.conversation_context import load_conversation_context


@pytest.mark.parametrize('quote', [
    'Leave the search and route work paused.',
    '继续停着，不要新增搜索或路线。',
    "That's only a question: keep the S$1,000 ceiling and the pause.",
])
def test_current_restrictive_maintenance_survives_denied_model_and_replay(agent, monkeypatch, quote):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    deny(monkeypatch)
    mid = uuid4().hex
    response = post(agent, quote, message_id=mid)
    assert response.status_code == 200, response.text
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
    replay = post(agent, quote, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert not agent.calls
    assert replay.json()['preference_state'] == response.json()['preference_state']


def test_current_couple_proof_is_rebuilt_after_independent_ad_read_request(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    prior = '我在帮表哥和他太太找房，他们夫妻两个人搬，我不入住。别急着铺一长串广告。先问他们每月预算。'
    agent.actions.append({'task_context': proposal('先问他们每月预算', 'needs'), 'reply': '他们每月预算是多少？'})
    first = post(agent, prior)
    assert first.status_code == 200, first.text
    text = '家里有屋主没关系，浴室共用也行。能小煮更好，不能也可以。'
    clauses = source_clauses(text)
    agent.actions.append({'task_context': proposal(text, 'needs'), 'changes': {
        'landlord_cohabitation_accepted': True, 'private_bathroom_required': False,
        'cooking_required': True, 'cooking_minimum': 'light',
        'soft_fields': ['cooking_required'], 'evidence_clauses': {
            'landlord_cohabitation_accepted': clauses.index('家里有屋主没关系'),
            'private_bathroom_required': clauses.index('浴室共用也行'),
            'cooking_required': clauses.index('能小煮更好'),
            'cooking_minimum': clauses.index('能小煮更好')}}, 'reply': ''})
    mid = uuid4().hex
    response = post(agent, text, revision=first.json()['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    values = {v['field']: v for v in response.json()['preference_state']['values']}
    assert values['landlord_resident.accepted']['value'] is True
    assert values['private_bathroom.required']['value'] is False
    assert values['cooking.required']['value'] is True
    assert values['cooking.required']['strength'] == 'soft'
    for value in values.values():
        assert value['source_message_id'] == mid
        assert text[slice(*value['evidence_span'])] == value['evidence_text']
    count = len(agent.calls)
    replay = post(agent, text, revision=first.json()['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['preference_state'] == response.json()['preference_state']
    assert len(agent.calls) == count

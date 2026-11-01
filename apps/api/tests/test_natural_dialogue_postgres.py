"""Actual transactions and cold/replay control, scripted transport, no provider."""
import json
from pathlib import Path
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_directive_envelope_controls_postgres import deny
from test_owned_conversational_completion_postgres import cold_process_state
from test_rental_task_lifecycle_v2_postgres import events_for, qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.domain.preferences import PreferenceState, PreferenceValue
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowRun, UserTask
from api.services.conversation_context import load_conversation_context
from api.services.conversation_tools import ConversationTools

FIXTURES = Path(__file__).parent / 'fixtures'
STOP = '先暂停找房和查路线，等我说继续'


def preferences_only(monkeypatch):
    calls = []
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        calls.append(call.tool)
        assert call.tool == 'preferences.propose', 'Save/consultation cannot grant search or route work'
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    return calls


def cold_and_replay(client, message, mid, body, *, revision):
    with client.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=client.task)
        assert context.search_paused
        values = context.preferences.values
        run = session.get(RentalWorkflowRun, body['workflow_run_id'])
        assert run.time_budget_ms == 40000 and run.max_tool_calls == 4
        before = list(session.scalars(select(RentalWorkflowEvent.id).where(RentalWorkflowEvent.run_id == run.id)))
    cold_process_state(client, paused=True, values=values)
    model_count = len(client.calls)
    replay = post(client, message, revision=revision, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(client.calls) == model_count
    with client.factory() as session:
        after = list(session.scalars(select(RentalWorkflowEvent.id).where(RentalWorkflowEvent.run_id == run.id)))
    assert set(before) == set(after)


@pytest.mark.parametrize('native', [False, True])
def test_original_typed_needs_save_with_explicit_stop_cold_read_and_replay(agent, monkeypatch, native):  # noqa: F811
    qualified_runtime(agent, monkeypatch, native=native)
    calls = preferences_only(monkeypatch)
    fixture = json.loads((FIXTURES / 'source31_natural_proposal.json').read_text())
    message = fixture['message'] + '只先记录这些条件。' + STOP + '。'
    purpose = proposal('只先记录这些条件', 'needs')
    purpose.update(control='pause', control_quote=STOP)
    agent.actions.append({'task_context': purpose, 'changes': fixture['changes'], 'reply': ''})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    values = {v['field']: v for v in body['preference_state']['values']}
    assert values['household.occupants']['value'] == 1
    assert values['budget.max_monthly_sgd']['value'] == 1250
    assert values['landlord_resident.accepted']['value'] is True
    assert body['preference_state']['profile'] == 'professional'
    assert calls == ['preferences.propose']
    assert not any(e.payload.get('rejected_targets') for e in events_for(agent, body)
        if e.event_type == 'agent.task_requirement_groups')
    for value in values.values():
        assert message[slice(*value['evidence_span'])] == value['evidence_text']
    cold_and_replay(agent, message, mid, body, revision=0)


@pytest.mark.parametrize('tail,accepted', [
    ('另一位租客跟我共用同一个卧室。', False),
    ('同事也会入住这个房间。', False),
    ('室友住另一间卧室。', True),
    ('我一个人住这间卧室。', True),
])
def test_shared_room_conflict_is_atomic_but_other_room_or_self_does_not_refute_one(agent, monkeypatch, tail, accepted):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    preferences_only(monkeypatch)
    message = '我自己住一间房。' + tail + '房租上限1250。只先记录这些条件。' + STOP + '。'
    purpose = proposal('只先记录这些条件', 'needs')
    purpose.update(control='pause', control_quote=STOP)
    action = {'task_context': purpose, 'changes': {'occupants': 1, 'budget_ceiling_sgd': 1250}, 'reply': ''}
    agent.actions.extend([action] * 4)
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    if accepted:
        assert values['household.occupants'] == 1 and values['budget.max_monthly_sgd'] == 1250
    else:
        assert not {'household.occupants', 'budget.max_monthly_sgd'} & set(values)
        assert any(e.payload.get('rejected_targets') for e in events_for(agent, body)
            if e.event_type == 'agent.task_requirement_groups')
    cold_and_replay(agent, message, mid, body, revision=0)


@pytest.mark.parametrize('native', [False, True])
def test_original_hypothetical_consultation_delivered_without_adopting_budget_or_unpausing(agent, monkeypatch, native):  # noqa: F811
    qualified_runtime(agent, monkeypatch, native=native)
    baseline = PreferenceState(revision=1, values=(PreferenceValue(field='budget.max_monthly_sgd',
        value=1250, strength='hard', source_message_id='baseline', evidence_text='房租上限1250'),))
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = baseline.model_dump(mode='json')
        task.preference_revision = 1
    with monkeypatch.context() as denied:
        deny(denied)
        paused = post(agent, STOP + '。', revision=1)
    assert paused.status_code == 200, paused.text
    calls = preferences_only(monkeypatch)
    fixture = json.loads((FIXTURES / 'source31_factual_proposal.json').read_text())
    agent.actions.append(fixture['proposal'])
    mid = uuid4().hex
    response = post(agent, fixture['message'], revision=paused.json()['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert '主人房' in body['reply'] and '浴室' in body['reply'] and '900' in body['reply']
    assert not any(e.payload.get('delivery_rejection') for e in events_for(agent, body)
        if e.event_type == 'agent.task_completion')
    assert {v['field']: v['value'] for v in body['preference_state']['values']} == {'budget.max_monthly_sgd': 1250}
    assert not {'listings.search', 'commute.compare'} & set(calls)
    cold_and_replay(agent, fixture['message'], mid, body, revision=paused.json()['preference_revision'])

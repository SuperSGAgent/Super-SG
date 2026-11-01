"""SOURCE28 real persistence/replay, scripted transport; no live-model evidence."""
import json
import os
import subprocess
import sys
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select, text
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_directive_envelope_controls_postgres import deny
from test_rental_task_lifecycle_v2_postgres import events_for, qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.domain.preferences import PreferenceState, PreferenceValue
from api.persistence.models import RentalWorkflowToolRun, UserTask
from api.services.conversation_context import load_conversation_context


def cold_process_state(client, *, paused, values):
    """New interpreter, real committed PG read; no inherited module caches."""
    program = '''
import json, os, re, sys
from uuid import UUID
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from api.services.conversation_context import load_conversation_context
identity = json.loads(sys.stdin.read())
schema = identity['schema']
assert re.fullmatch(r'rental_fallback_test_[0-9a-f]{32}', schema)
engine = create_engine(os.environ['TEST_DATABASE_URL'],
    connect_args={'options': '-csearch_path=' + schema})
with Session(engine) as session:
    session.execute(text('SET TRANSACTION READ ONLY'))
    context = load_conversation_context(session,
        user_id=identity['user_id'], task_id=UUID(identity['task_id']))
    print(json.dumps({'paused': context.search_paused,
        'values': [value.model_dump(mode='json') for value in context.preferences.values]}))
engine.dispose()
'''
    with client.factory() as session:
        schema = session.scalar(text('SELECT current_schema()'))
    result = subprocess.run([sys.executable, '-B', '-c', program],
        input=json.dumps({'user_id': str(USER_ID), 'task_id': str(client.task), 'schema': schema}),
        text=True, capture_output=True, timeout=15, check=False,
        env=os.environ | {'PYTHONDONTWRITEBYTECODE': '1'})
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {'paused': paused,
        'values': [value.model_dump(mode='json') for value in values]}


def paused_baseline(client, monkeypatch):
    state = PreferenceState(revision=1, values=(PreferenceValue(
        field='budget.max_monthly_sgd', value=1000, strength='hard',
        source_message_id='owned-baseline', evidence_text='实际上限1000'),))
    with client.factory.begin() as session:
        task = session.get(UserTask, client.task)
        task.preference_state = state.model_dump(mode='json')
        task.preference_revision = 1
    with monkeypatch.context() as denied:
        deny(denied)
        response = post(client, '先不找房。', revision=1)
    assert response.status_code == 200, response.text
    with client.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=client.task)
        assert context.search_paused
        return response.json()['preference_revision'], context.preferences.values


@pytest.mark.parametrize('native', [False, True])
@pytest.mark.parametrize('message,quote,reply', [
    ('如果预算是800，会不会少很多？只是问问，不改实际上限。',
     '如果预算是800，会不会少很多？', '较低预算通常会减少选择，但未查询库存，不能断言数量；实际预算不变。'),
    ('顺便问，广告说portable aircon，通常是移动空调吧？',
     '通常是移动空调吧', 'portable aircon通常指移动式空调，具体设备仍需核对广告或房东。'),
])
def test_consultation_keeps_owned_needs_and_pause_after_cold_read_and_replay(
        agent, monkeypatch, native, message, quote, reply):  # noqa: F811
    qualified_runtime(agent, monkeypatch, native=native)
    revision, values = paused_baseline(agent, monkeypatch)
    agent.actions.append({'task_context': proposal(quote, 'factual'), 'reply': reply})
    mid = uuid4().hex
    response = post(agent, message, revision=revision, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['reply'] == reply
    assert len(agent.calls) == 1 and body['conversation_agent']['tool_calls'] == 0
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert context.search_paused and context.preferences.values == values
        assert not list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
    cold_process_state(agent, paused=True, values=values)
    replay = post(agent, message, revision=revision, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == reply and len(agent.calls) == 1
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert context.search_paused and context.preferences.values == values


@pytest.mark.parametrize('native', [False, True])
@pytest.mark.parametrize('resume', ['解除暂停', '恢复比较'])
def test_full_current_resume_survives_new_session_and_idempotent_replay(
        agent, monkeypatch, native, resume):  # noqa: F811
    qualified_runtime(agent, monkeypatch, native=native)
    revision, values = paused_baseline(agent, monkeypatch)
    purpose = proposal('先问我预算', 'factual')
    purpose.update(control='resume', control_quote=resume)
    agent.actions.append({'task_context': purpose, 'reply': '请确认预算上限是多少？'})
    mid = uuid4().hex
    message = resume + '，先问我预算。'
    response = post(agent, message, revision=revision, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == 1 and body['conversation_agent']['tool_calls'] == 0
    assert any(event.event_type == 'assistance.search_mode' and not event.payload['paused']
               for event in events_for(agent, body))
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert not context.search_paused and context.preferences.values == values
    cold_process_state(agent, paused=False, values=values)
    replay = post(agent, message, revision=revision, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert len(agent.calls) == 1
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert not context.search_paused and context.preferences.values == values

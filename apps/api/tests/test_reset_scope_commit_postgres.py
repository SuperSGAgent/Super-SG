"""Exact generated reset scope survives owned observation commit and cold replay."""
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_constraint_fidelity import preference
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.domain.conversation_agent import UpdatePreferences
from api.domain.preferences import PreferenceState
from api.persistence.models import (
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
    UserTask,
)
from api.services.conversation_context import ConversationContext
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize('message', ['广告写着“重新开始”。', '如果我说重新开始，会怎样？', '朋友说重新开始。'])
def test_noncurrent_reset_quote_cannot_mint_generated_removal_exemption(message):
    prior = PreferenceState(values=(preference('landlord_resident.accepted', True),))
    tools = ConversationTools(ConversationContext(preferences=prior), message=message,
        message_id='current', user_id='owner', task_id=uuid4())
    with pytest.raises(ValueError):
        tools.prepare_preference_change(UpdatePreferences(tool='preferences.propose',
            reset_search=True, reset_quote='重新开始'))


def seed(client):
    with client.factory.begin() as session:
        task = session.get(UserTask, client.task)
        task.preference_state = PreferenceState(values=(
            preference('landlord_resident.accepted', True),
            preference('private_bathroom.required', True))).model_dump(mode='json')


def test_old_valued_qualified_reset_reaches_final_commit(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    seed(agent)
    message = '重新开始找房。'
    context = proposal('重新开始找房', 'needs')
    context.update(control='resume', control_quote='重新开始找房')
    agent.actions.append({'task_context': context,
        'changes': {'reset_search': True, 'reset_context_clause': 0}, 'reply': ''})
    response = post(agent, message)
    assert response.status_code == 200, response.text
    with agent.factory() as session:
        diagnostics = [(e.event_type, e.payload) for e in session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == response.json()['workflow_run_id'])) if 'reject' in e.event_type or 'proposal' in e.event_type or 'tool' in e.event_type or 'completion' in e.event_type]
    assert response.json()['preference_state']['values'] == [], json.dumps({'agent': response.json()['conversation_agent'], 'events': diagnostics}, ensure_ascii=False)


@pytest.mark.parametrize('sequence', ['mixed', 'repeated'])
@pytest.mark.parametrize('damage', ['none', 'owner', 'task', 'run', 'epoch', 'source', 'descriptor', 'parameters', 'missing', 'version'])
def test_owned_reset_scope_crash_fresh_final_commit_and_replay(agent, monkeypatch, sequence, damage):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    seed(agent)
    with agent.factory() as session:
        schema = session.connection().exec_driver_sql('select current_schema()').scalar_one()
    message = '重新开始找房。取消独卫要求。必须有冷气。再重新开始找房。预算最多1400。'
    mid = uuid4().hex
    case = {'schema': schema, 'owner': USER_ID, 'task_id': str(agent.task),
        'mid': mid, 'message': message, 'sequence': sequence, 'mode': 'crash'}
    worker = Path(__file__).with_name('reset_scope_process_worker.py')
    env = {**os.environ, 'RESET_SCOPE_CASE': json.dumps(case)}
    crashed = subprocess.run([sys.executable, str(worker)], env=env, capture_output=True,
        text=True, timeout=20, check=False)
    assert crashed.returncode == 76, crashed.stdout + crashed.stderr
    count = 1 if sequence == 'mixed' else 4
    with agent.factory.begin() as session:
        run = session.scalar(select(RentalWorkflowRun).where(
            RentalWorkflowRun.task_id == agent.task, RentalWorkflowRun.client_message_id == mid))
        assert run.tool_calls_used == count
        rows = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == run.id).order_by(RentalWorkflowToolRun.created_at)))
        assert len(rows) == count and all(row.status == 'succeeded' for row in rows), [(row.status, row.error_code, row.error_detail) for row in rows]
        scope = rows[0].result['_rental_observation']['fields'].get('reset_reduction_scope')
        assert scope is not None and scope['schema'] == 'rental-server-reset-scope-v1'
        if sequence == 'mixed':
            assert {op['evidence_text'] for op in rows[0].parameters['patch']['operations']} == {'重新开始找房', '取消独卫要求'}
        deadline = run.deadline_at
        run_id = run.id
        run.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        if damage == 'parameters':
            rows[0].parameters = {**rows[0].parameters, 'foreign': True}
        elif damage != 'none':
            result = json.loads(json.dumps(rows[0].result))
            saved_scope = result['_rental_observation']['fields']['reset_reduction_scope']
            if damage == 'missing':
                result['_rental_observation']['fields'].pop('reset_reduction_scope')
            elif damage == 'descriptor':
                saved_scope['generated_removals'][0]['evidence_text'] = '取消独卫要求'
            else:
                key = {'owner': 'owner_id', 'task': 'task_id', 'run': 'run_id',
                    'epoch': 'epoch', 'source': 'message_id', 'version': 'schema'}[damage]
                saved_scope[key] = 99 if key == 'epoch' else 'foreign'
            rows[0].result = result
    env['RESET_SCOPE_CASE'] = json.dumps({**case, 'mode': 'resume'})
    resumed = subprocess.run([sys.executable, str(worker)], env=env, capture_output=True,
        text=True, timeout=20, check=False)
    if damage != 'none':
        assert resumed.returncode != 0, resumed.stdout + resumed.stderr
        with agent.factory() as session:
            run = session.get(RentalWorkflowRun, run_id)
            assert run.tool_calls_used == count
            prior = session.get(UserTask, agent.task)
            assert {value['field'] for value in prior.preference_state['values']} == {
                'landlord_resident.accepted', 'private_bathroom.required'}
        return
    assert resumed.returncode == 0, resumed.stdout + resumed.stderr
    result = json.loads(resumed.stdout)
    assert result['model_calls'] == 0
    body = result['response']
    values = {item['field']: item['value'] for item in body['preference_state']['values']}
    assert values == ({} if sequence == 'mixed' else {'budget.max_monthly_sgd': 1400})
    assert body['conversation_agent']['model_calls'] == 1 and body['conversation_agent']['total_tokens'] == 73
    assert body['conversation_agent']['tool_calls'] == count
    with agent.factory() as session:
        run = session.get(RentalWorkflowRun, run_id)
        assert run.tool_calls_used == count and run.deadline_at == deadline
    assert post(agent, message, message_id=mid).json()['replayed']
    assert not agent.calls


def test_owned_helper_room_answer_uses_same_actor_at_final_write(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    message = '我在帮爸爸了解房间，我本人不会入住。先问爸爸最需要确认的一项。'
    agent.actions.append({'task_context': proposal('先问爸爸最需要确认的一项', 'needs'),
        'reply': '爸爸是否必须要独卫？'})
    first = post(agent, message)
    assert first.status_code == 200, first.text
    message = '他必须有独卫。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'private_bathroom_required': True}, 'reply': ''})
    response = post(agent, message, revision=first.json()['preference_revision'])
    assert response.status_code == 200, response.text
    assert next(value['value'] for value in response.json()['preference_state']['values']
        if value['field'] == 'private_bathroom.required') is True


@pytest.mark.parametrize('key', ['owner_id', 'task_id', 'message_id', 'epoch'])
def test_final_writer_rejects_foreign_actor_identity_without_saving(agent, monkeypatch, key):  # noqa: F811
    from api.services.rental_preferences import RentalPreferenceService

    qualified_runtime(agent, monkeypatch)
    original = RentalPreferenceService.commit
    def tampered(self, **kwargs):
        if kwargs.get('actor_context') is not None:
            kwargs['owned_context'] = {**kwargs['owned_context'], key: 99 if key == 'epoch' else 'foreign'}
        return original(self, **kwargs)
    monkeypatch.setattr(RentalPreferenceService, 'commit', tampered)
    message = '我必须有独卫。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'private_bathroom_required': True}, 'reply': ''})
    response = post(agent, message)
    assert response.status_code == 422, response.text
    with agent.factory() as session:
        assert not session.get(UserTask, agent.task).preference_state['values']

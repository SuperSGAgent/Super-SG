"""Controlled actual HTTP input dependencies; no external model/provider calls."""
import pytest
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.persistence.models import RentalWorkflowEvent

DESTINATION_FIELDS = ['destination.school', 'destination.workplace', 'destination.frequent']


def personal_intake(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    message = '帮我找两个房间，月租最多1580。先问我关键的一项。'
    agent.actions.append({'task_context': proposal('帮我找两个房间', requested_count=2),
        'changes': {'budget_ceiling_sgd': 1580}, 'reply': ''})
    first = post(agent, message)
    assert first.status_code == 200, first.text
    assert '几个人' in first.json()['reply']
    message = '实际只有我一个人住。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'occupants': 1}, 'reply': ''})
    second = post(agent, message, revision=first.json()['preference_revision'])
    assert second.status_code == 200, second.text
    values = {v['field']: v['value'] for v in second.json()['preference_state']['values']}
    assert values['budget.max_monthly_sgd'] == 1580 and values['household.occupants'] == 1
    assert second.json()['conversation_agent']['tool_calls'] == 1
    record_private(agent, first.json())
    record_private(agent, second.json())
    return first.json(), second.json()


def test_personal_party_answer_delivers_exact_persisted_next_destination_question(agent, monkeypatch):  # noqa: F811
    _first, second = personal_intake(agent, monkeypatch)
    with agent.factory() as session:
        question = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == second['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_progressive_question'))
        assert question is not None, second['reply']
        assert question.payload['target_fields'] == DESTINATION_FIELDS
        span = question.payload['span']
        assert second['reply'][slice(*span)] == question.payload['text']


def checkpoint(agent, body):  # noqa: F811
    with agent.factory() as session:
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        return event.payload['state']


@pytest.mark.parametrize('message,changes,field', [
    ('我在NUS上学。', {'school': 'NUS'}, 'destination.school'),
    ('我在NUS工作。', {'workplace': 'NUS'}, 'destination.workplace'),
    ('我经常去NUS。', {'frequent_destination': 'NUS'}, 'destination.frequent'),
])
def test_exact_next_destination_alias_continues_original_goal_after_fresh_load(agent, monkeypatch, message, changes, field):  # noqa: F811
    from uuid import uuid4

    from test_rental_task_lifecycle_v2_postgres import install_inventory_io

    rows, calls, _ = install_inventory_io(agent, monkeypatch)
    first, second = personal_intake(agent, monkeypatch)
    origin_id = checkpoint(agent, first)['continued_work'][0]['goal_id']
    epoch = checkpoint(agent, second)['epoch']
    # Fresh SQLAlchemy session independently verifies the exact last delivered proof.
    from rental_chat_test_support import USER_ID

    from api.services.rental_active_goals import _origin, _question, load_pending_work
    with agent.factory() as session:
        refs = load_pending_work(session, user_id=USER_ID, task_id=agent.task, epoch=epoch)
        assert len(refs) == 1
        origin = _origin(session, refs[0], owner_id=USER_ID, task_id=agent.task, epoch=epoch)
        requirement = _question(session, refs[0], task_id=agent.task, epoch=epoch,
            latest_run_id=second['workflow_run_id'], original_kind=origin.kind)
        assert requirement.kind == 'destination'
        assert _question(session, refs[0], task_id=agent.task, epoch=epoch,
            latest_run_id=second['workflow_run_id'], original_kind='source_browse') is None
    mid = uuid4().hex
    agent.actions.append({'task_context': proposal(message, 'needs'), 'changes': changes, 'reply': ''})
    response = post(agent, message, revision=second['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    record_private(agent, body)
    assert calls == ['preferences.propose', 'preferences.propose', 'preferences.propose',
        'places.lookup', 'listings.search', 'commute.compare'], body
    state = checkpoint(agent, body)
    assert state['continued_work'] == []  # Actual comparison delivered, not merely a tool result.
    assert any(item['goal_id'] == origin_id and item['status'] == 'delivered' for item in state['completion'])
    assert set(body['advisor']['candidate_ids']) == {str(row.listing_id) for row in rows}
    before = len(calls), len(agent.calls)
    replay = post(agent, message, revision=second['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and before == (len(calls), len(agent.calls))


@pytest.mark.parametrize('message,changes,extra', [
    ('现在暂停新找房和新路线。我在NUS上学。', {'school': 'NUS'}, 'pause'),
    ('我在NUS上学。请解释押金是什么。', {'school': 'NUS'}, 'factual'),
    ('我想住Clementi。', {'residence_area': 'Clementi'}, 'unrelated'),
    ('广告说：“我在NUS上学。”', {'school': 'NUS'}, 'source'),
    ('假如我在NUS上学。', {'school': 'NUS'}, 'hypothetical'),
])
def test_nonanswer_or_paused_competing_answer_cannot_revive_personal_work(agent, monkeypatch, message, changes, extra):  # noqa: F811
    from api.llm.contracts import LLMErrorCode, LLMRuntimeError
    from api.services.conversation_tools import ConversationTools
    original = ConversationTools.execute
    calls = []
    def execute(self, call, **kwargs):
        calls.append(call.tool)
        assert call.tool == 'preferences.propose', 'An inactive answer granted external execution'
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    _first, second = personal_intake(agent, monkeypatch)
    from test_task_composition_v2_postgres import runtime_for
    runtime_for(agent, monkeypatch)
    context = proposal('我在NUS上学' if extra in {'pause', 'factual'} else message, 'needs')
    if extra == 'pause':
        context.update(control='pause', control_quote='现在暂停新找房和新路线')
    if extra == 'factual':
        context['goals'] += proposal('请解释押金是什么', 'factual')['goals']
    agent.actions.append({'task_context': context, 'changes': changes, 'reply': ''})
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT) for _ in range(3)])
    response = post(agent, message, revision=second['preference_revision'])
    assert response.status_code == 200, response.text
    body = response.json()
    record_private(agent, body)
    state = checkpoint(agent, body)
    assert not any(ref.get('activation') for ref in state['continued_work'])
    assert all(call == 'preferences.propose' for call in calls)
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    if extra in {'source', 'hypothetical'}:
        assert 'destination.school' not in values
    if extra == 'pause':
        assert state['search_paused'] and values['destination.school'] == 'NUS'


@pytest.mark.parametrize('damage', ['requirement', 'target_fields', 'schema', 'text', 'goal_kind',
    'owner_id', 'task_id', 'source_message_id', 'epoch', 'preference_revision', 'span'])
def test_destination_question_semantics_cannot_be_forged_even_with_resigned_pointer(agent, monkeypatch, damage):  # noqa: F811
    from copy import deepcopy

    from api.services.conversation_tools import ConversationTools
    from api.services.rental_task_lifecycle import digest
    first, second = personal_intake(agent, monkeypatch)
    with agent.factory.begin() as session:
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == second['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_progressive_question'))
        changed = deepcopy(event.payload)
        if damage == 'requirement':
            changed['requirement']['answer_mode'] = 'singleton'
        elif damage == 'target_fields':
            changed['target_fields'] = ['location.area']
        elif damage == 'schema':
            changed['schema'] = 'rental-delivered-intake-question-v1'
        elif damage == 'text':
            changed['text'] = 'arbitrary question'
        elif damage != 'goal_kind':
            changed[damage] = [0, 3] if damage == 'span' else 999 if damage in {'epoch', 'preference_revision'} else 'foreign'
        else:
            # Turn a destination-question continuation into a source-only origin.
            origin_event = session.scalar(select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id == first['workflow_run_id'],
                RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint',
                RentalWorkflowEvent.sequence == checkpoint(agent, second)['continued_work'][0]['checkpoint_sequence']))
            original_payload = deepcopy(origin_event.payload)
            original_payload['state']['purpose']['goals'][0]['kind'] = 'source_browse'
            origin_event.payload = original_payload
        event.payload = changed
        last = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == second['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        payload = deepcopy(last.payload)
        payload['state']['continued_work'][0]['question']['payload_sha256'] = digest(changed)
        last.payload = payload
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        assert call.tool == 'preferences.propose', 'Forged question granted execution'
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    message = '我在NUS上学。'
    agent.actions.append({'task_context': proposal(message, 'needs'), 'changes': {'school': 'NUS'}, 'reply': ''})
    response = post(agent, message, revision=second['preference_revision'])
    assert response.status_code == 200, response.text
    assert not any(ref.get('activation') for ref in checkpoint(agent, response.json())['continued_work'])


@pytest.fixture(autouse=True)
def diagnostic_trace(monkeypatch, request):
    import traceback
    from pathlib import Path

    from api.services import rental_task_lifecycle as lifecycle
    original = lifecycle.run_task_turn
    def traced(**kwargs):
        try:
            return original(**kwargs)
        except Exception:
            import os
            directory = os.getenv('RENTAL_INPUT_EVIDENCE_DIR')
            path = Path(directory) if directory else None
            if path is not None and path.exists():
                (path / (request.node.name + '.trace.log')).write_text(traceback.format_exc())
            raise
    monkeypatch.setattr(lifecycle, 'run_task_turn', traced)


def test_destination_activation_cold_process_hydrates_exact_subset_without_reexecution(agent, monkeypatch):  # noqa: F811
    import json
    import os
    import subprocess
    import sys
    from datetime import UTC, datetime, timedelta
    from pathlib import Path
    from uuid import uuid4

    from rental_chat_test_support import USER_ID

    from api.persistence.models import RentalWorkflowRun, RentalWorkflowToolRun

    first, second = personal_intake(agent, monkeypatch)
    original_id = checkpoint(agent, first)['continued_work'][0]['goal_id']
    with agent.factory() as session:
        schema = session.connection().exec_driver_sql('select current_schema()').scalar_one()
    message, mid = '我在NUS上学。', uuid4().hex
    case = {'schema': schema, 'owner': USER_ID, 'task_id': str(agent.task), 'mid': mid,
        'message': message, 'revision': second['preference_revision'], 'mode': 'crash'}
    worker = Path(__file__).with_name('rental_input_dependency_process_worker.py')
    env = {**os.environ, 'INPUT_DEPENDENCY_PROCESS_CASE': json.dumps(case)}
    result = subprocess.run([sys.executable, str(worker)], env=env,
        capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 76, result.stdout + result.stderr
    with agent.factory.begin() as session:
        run = session.scalar(select(RentalWorkflowRun).where(
            RentalWorkflowRun.task_id == agent.task, RentalWorkflowRun.client_message_id == mid))
        used, deadline = run.tool_calls_used, run.deadline_at
        assert used == 2
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id, RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        ref = event.payload['state']['continued_work'][0]
        assert ref['goal_id'] == original_id
        assert ref['activation']['answered_fields'] == ['destination.school']
        rows = list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == run.id)))
        assert {row.tool_name: row.status for row in rows} == {'preferences.propose': 'succeeded', 'places.lookup': 'running'}
        run.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    result = subprocess.run([sys.executable, str(worker)],
        env={**env, 'INPUT_DEPENDENCY_PROCESS_CASE': json.dumps({**case, 'mode': 'resume'})},
        capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    data = json.loads(result.stdout)
    body = data['response']
    assert data['process_model_calls'] == 0
    assert body['conversation_agent']['tool_calls'] == used
    assert 'TASK.PRIOR_CALL_IN_DOUBT' in body['conversation_agent']['errors']
    assert any(v['field'] == 'destination.school' and v['value'] == 'NUS' for v in body['preference_state']['values'])
    record_private(agent, body)
    cold = checkpoint(agent, body)
    assert any(item['goal_id'] == original_id and item['status'] == 'partial' for item in cold['completion'])
    replay = post(agent, message, revision=second['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    with agent.factory() as session:
        run = session.scalar(select(RentalWorkflowRun).where(
            RentalWorkflowRun.task_id == agent.task, RentalWorkflowRun.client_message_id == mid))
        assert run.deadline_at <= deadline and run.tool_calls_used == used


def record_private(agent, body):  # noqa: F811
    """Opt-in raw actual HTTP/event/tool receipt, never committed user history."""
    import json
    import os
    from pathlib import Path

    from api.persistence.models import RentalWorkflowToolRun
    directory = os.getenv('RENTAL_INPUT_EVIDENCE_DIR')
    if not directory:
        return
    path = Path(directory) / (body['workflow_run_id'] + '.private.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    assert not path.exists()
    with agent.factory() as session:
        events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id']).order_by(RentalWorkflowEvent.sequence)))
        tools = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        path.write_text(json.dumps({'response': body, 'events': [{'type': event.event_type,
            'payload': event.payload} for event in events], 'tools': [{'tool': tool.tool_name,
            'status': tool.status, 'parameters': tool.parameters, 'result': tool.result} for tool in tools]},
            ensure_ascii=False, default=str, indent=2))
        path.chmod(0o600)


@pytest.mark.parametrize('multiple', [False, True])
def test_supplied_endpoint_uncertainty_remains_execution_gap_not_missing_input_question(agent, monkeypatch, multiple):  # noqa: F811
    from api.services.conversation_tools import ConversationTools
    _first, second = personal_intake(agent, monkeypatch)
    original = ConversationTools.execute
    calls = []
    def execute(self, call, **kwargs):
        calls.append(call.tool)
        if call.tool == 'places.lookup':
            return {'status': 'failed', 'code': 'TEST.DESTINATION_PROVIDER_UNAVAILABLE'}
        assert call.tool == 'preferences.propose', 'Scope/provider uncertainty incorrectly permitted search'
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    message = '我在NUS上学，在SMU工作。' if multiple else '我在NUS上学。'
    changes = {'school': 'NUS', **({'workplace': 'SMU'} if multiple else {})}
    agent.actions.append({'task_context': proposal(message, 'needs'), 'changes': changes, 'reply': ''})
    response = post(agent, message, revision=second['preference_revision'])
    assert response.status_code == 200, response.text
    body = response.json()
    record_private(agent, body)
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    assert values['destination.school'] == 'NUS'
    if multiple:
        assert values['destination.workplace'] == 'SMU'
        assert calls == ['preferences.propose']
        assert 'TASK.DESTINATION_SCOPE_UNRESOLVED' in checkpoint(agent, body)['execution_blockers']
    else:
        assert calls == ['preferences.propose', 'places.lookup']
        assert 'TASK.DESTINATION_UNRESOLVED' in checkpoint(agent, body)['execution_blockers']
    with agent.factory() as session:
        question = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_progressive_question'))
        if multiple:
            assert question is not None and question.payload['schema'] == 'rental-delivered-destination-question-v3'
            assert '保留哪个' in body['reply']
        else:
            assert question is None  # An outage is not missing user input.

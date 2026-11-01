"""One current answer advances only a proven unfinished accepted goal."""
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.persistence.models import RentalWorkflowEvent


def first_browse(agent, monkeypatch):  # noqa: F811
    from api.services.conversation_tools import ConversationTools
    calls = []
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        if call.tool == 'listings.search':
            calls.append(self.message_id)
            return {'status': 'failed', 'code': 'TEST.SCRIPTED_SOURCE_UNAVAILABLE'}
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    qualified_runtime(agent, monkeypatch)
    message = '先给两条广告让我有个数吧。你最想先问我什么？'
    context = proposal('先给两条广告让我有个数吧', 'source_browse', display_count=2)
    agent.actions.append({'task_context': context, 'reply': ''})
    response = post(agent, message)
    assert response.status_code == 200, response.text
    assert '预算' in response.json()['reply']
    return response.json(), calls


def test_current_needs_save_despite_rejected_historical_goal_and_proven_pending_goal_continues(agent, monkeypatch):  # noqa: F811
    first, calls = first_browse(agent, monkeypatch)
    message = '我一个人的月租上限先按1600，水电网和其他杂费分开核对。'
    context = proposal('我一个人的月租上限先按1600', 'needs')
    context['goals'] += proposal('先给两条广告让我有个数吧', 'source_browse', display_count=2)['goals']
    agent.actions.append({'task_context': context,
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1600}, 'reply': ''})
    from api.llm.contracts import LLMErrorCode, LLMRuntimeError
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT) for _ in range(3)])
    response = post(agent, message, revision=first['preference_revision'])
    assert response.status_code == 200, response.text
    body = response.json()
    values = {item['field']: item['value'] for item in body['preference_state']['values']}
    assert values['budget.max_monthly_sgd'] == 1600 and values['household.occupants'] == 1
    assert len(calls) == 2
    with agent.factory() as session:
        checkpoint = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        assert all(goal['kind'] == 'needs' for goal in checkpoint.payload['state']['purpose']['goals'])
        assert checkpoint.payload['state']['continued_work']
        assert checkpoint.payload['state']['completion'][-1]['goal_id']


def test_pending_work_without_delivered_question_proof_never_grants_execution(agent, monkeypatch):  # noqa: F811
    first, calls = first_browse(agent, monkeypatch)
    with agent.factory.begin() as session:
        for event in session.scalars(select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id == first['workflow_run_id'],
                RentalWorkflowEvent.event_type == 'agent.rental_progressive_question')):
            event.payload = {**event.payload, 'reply_sha256': 'unproven'}
    message = '一个人住，预算最多1600。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1600}, 'reply': ''})
    from api.llm.contracts import LLMErrorCode, LLMRuntimeError
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT) for _ in range(3)])
    response = post(agent, message, revision=first['preference_revision'])
    assert response.status_code == 200, response.text
    assert len(calls) == 1


@pytest.mark.parametrize('damage', ['owner', 'task', 'epoch', 'run', 'message', 'turn', 'checkpoint', 'goal'])
def test_foreign_stale_or_damaged_origin_cannot_authorize_pending_search(agent, monkeypatch, damage):  # noqa: F811
    first, calls = first_browse(agent, monkeypatch)
    with agent.factory.begin() as session:
        checkpoint = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == first['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        payload = __import__('copy').deepcopy(checkpoint.payload)
        key = {'owner': 'owner_id', 'task': 'task_id', 'epoch': 'epoch', 'run': 'run_id',
            'message': 'message_id', 'turn': 'turn_sequence', 'checkpoint': 'checkpoint_sha256', 'goal': 'goal_id'}[damage]
        payload['state']['continued_work'][0][key] = (
            999 if key in {'epoch', 'turn_sequence'} else 'f' * 64 if key.endswith('sha256') or key == 'goal_id'
            else str(uuid4()))
        checkpoint.payload = payload
    message = '一个人住，预算最多1600。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1600}, 'reply': ''})
    response = post(agent, message, revision=first['preference_revision'])
    assert response.status_code == 200, response.text
    assert len(calls) == 1
    assert any(item['field'] == 'budget.max_monthly_sgd' for item in response.json()['preference_state']['values'])


@pytest.mark.parametrize('message', ['一个人住，预算最多1600，只保存条件，先不找房。',
    '一个人住，预算最多1600。请解释押金这个词。'])
def test_pause_or_competing_current_goal_leaves_pending_work_inactive(agent, monkeypatch, message):  # noqa: F811
    first, calls = first_browse(agent, monkeypatch)
    context = proposal('一个人住', 'needs')
    if '解释' in message:
        context['goals'] += proposal('请解释押金这个词', 'factual')['goals']
    agent.actions.append({'task_context': context,
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1600}, 'reply': '押金是履约保证金，具体退还条件应查合同。'})
    from api.llm.contracts import LLMErrorCode, LLMRuntimeError
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT) for _ in range(3)])
    response = post(agent, message, revision=first['preference_revision'])
    assert response.status_code == 200, response.text
    assert len(calls) == 1


def test_interrupted_question_does_not_later_revive_an_old_goal_implicitly(agent, monkeypatch):  # noqa: F811
    first, calls = first_browse(agent, monkeypatch)
    message = '先解释一下押金是什么意思。'
    agent.actions.append({'task_context': proposal(message, 'factual'), 'reply': '押金是履约保证金，具体条件以合同为准。'})
    interrupted = post(agent, message, revision=first['preference_revision'])
    assert interrupted.status_code == 200, interrupted.text
    message = '一个人住，预算最多1600。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1600}, 'reply': ''})
    response = post(agent, message, revision=interrupted.json()['preference_revision'])
    assert response.status_code == 200, response.text
    assert len(calls) == 1 and '仍未完成' in response.json()['reply']


def test_completed_source_examples_are_not_restarted_when_budget_is_answered(agent, monkeypatch):  # noqa: F811
    from test_advisor_ranking import inventory
    from test_rental_advice_delivery import fixture

    from api.services.conversation_tools import ConversationTools
    from api.services.search import _projection_metadata

    qualified_runtime(agent, monkeypatch)
    import traceback

    from api.routes import rental_chat
    original_log = rental_chat.logger.error
    traces = []
    def record_error(*args, **kwargs):
        traces.append(traceback.format_exc())
        original_log(*args, **kwargs)
    monkeypatch.setattr(rental_chat.logger, 'error', record_error)
    _, row, _ = fixture(quote='普通房，单人900/月。', offer_quote='单人900/月', amount=900)
    rows = (row, row.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(),
        'title': 'IndependentSourceTwo', 'address': 'Blk 333 Clementi Avenue'}))
    calls = []
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        if call.tool == 'listings.search':
            calls.append(self.message_id)
            from api.domain.search import ListingSearchRequest
            self.search_request = ListingSearchRequest()
            self.search_result = inventory(*rows).model_copy(update={'projection': _projection_metadata(kwargs['session'])})
            from api.domain.preference_identity import state_identity
            self.search_identity = state_identity(self.state)
            self.observed_listing_ids.update(item.listing_id for item in rows)
            cards = [self.card(item, detail=True) for item in rows]
            return {'status': 'succeeded', 'listings': cards, 'catalog_revision': self.search_result.projection.catalog_revision}
        if call.tool == 'listings.detail':
            item = next(row for row in rows if row.listing_id == call.listing_id)
            return {'status': 'succeeded', 'listing': self.card(item, detail=True)}
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    message = '先给两条广告让我有个数吧。'
    agent.actions.append({'task_context': proposal(message, 'source_browse', display_count=2), 'reply': ''})
    first = post(agent, message)
    assert first.status_code == 200, first.text + '\n'.join(traces)
    with agent.factory() as session:
        checkpoint = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == first.json()['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        assert checkpoint.payload['state']['completion'][0]['status'] == 'delivered', (checkpoint.payload['state']['completion'], first.json()['reply'])
        assert checkpoint.payload['state']['continued_work'] == []
    message = '一个人住，预算最多1600。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1600}, 'reply': ''})
    second = post(agent, message, revision=first.json()['preference_revision'])
    assert second.status_code == 200, second.text
    assert len(calls) == 1


def test_current_answer_and_pending_goal_recover_in_fresh_process_without_reexecution(agent, monkeypatch):  # noqa: F811
    import json
    import os
    import subprocess
    import sys
    from datetime import UTC, datetime, timedelta
    from pathlib import Path

    from rental_chat_test_support import USER_ID

    from api.persistence.models import RentalWorkflowRun, RentalWorkflowToolRun

    first, calls = first_browse(agent, monkeypatch)
    with agent.factory() as session:
        schema = session.connection().exec_driver_sql('select current_schema()').scalar_one()
    message, mid = '一个人住，预算最多1600。', uuid4().hex
    case = {'schema': schema, 'owner': USER_ID, 'task_id': str(agent.task), 'mid': mid,
        'message': message, 'revision': first['preference_revision'], 'mode': 'crash'}
    worker = Path(__file__).with_name('owned_pending_goal_process_worker.py')
    env = {**os.environ, 'PENDING_GOAL_PROCESS_CASE': json.dumps(case)}
    result = subprocess.run([sys.executable, str(worker)], env=env,
        capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 75, result.stdout + result.stderr
    with agent.factory.begin() as session:
        run = session.scalar(select(RentalWorkflowRun).where(
            RentalWorkflowRun.task_id == agent.task, RentalWorkflowRun.client_message_id == mid))
        used, deadline = run.tool_calls_used, run.deadline_at
        assert used == 2
        checkpoint = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id, RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        ref = checkpoint.payload['state']['continued_work'][0]
        assert ref['activation']['message_id'] == mid
        assert ref['goal_id'] != checkpoint.payload['state']['nodes'][0]['goal_ids'][0]
        rows = list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == run.id)))
        assert {row.tool_name: row.status for row in rows} == {
            'preferences.propose': 'succeeded', 'listings.search': 'running'}
        run.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    result = subprocess.run([sys.executable, str(worker)],
        env={**env, 'PENDING_GOAL_PROCESS_CASE': json.dumps({**case, 'mode': 'resume'})},
        capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    data = json.loads(result.stdout); body = data['response']
    assert data['process_model_calls'] == 0
    assert body['conversation_agent']['model_calls'] == 1
    assert body['conversation_agent']['tool_calls'] == used
    assert 'TASK.PRIOR_CALL_IN_DOUBT' in body['conversation_agent']['errors']
    assert any(item['field'] == 'budget.max_monthly_sgd' and item['value'] == 1600
        for item in body['preference_state']['values'])
    replay = post(agent, message, revision=first['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert len(calls) == 1
    with agent.factory() as session:
        run = session.scalar(select(RentalWorkflowRun).where(
            RentalWorkflowRun.task_id == agent.task, RentalWorkflowRun.client_message_id == mid))
        assert run.deadline_at <= deadline and run.tool_calls_used == used


@pytest.mark.parametrize('damage', ['owner_id', 'source_message_id', 'epoch', 'target_fields', 'text', 'span', 'preference_revision'])
def test_question_metadata_must_match_actual_delivered_core_question(agent, monkeypatch, damage):  # noqa: F811
    first, calls = first_browse(agent, monkeypatch)
    with agent.factory.begin() as session:
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == first['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_progressive_question'))
        changed = {**event.payload}
        changed[damage] = ([0, 3] if damage == 'span' else ['household.occupants'] if damage == 'target_fields'
            else 999 if damage in {'epoch', 'preference_revision'} else 'not-the-delivered-question')
        event.payload = changed
        # Re-sign the owned pointer so each case exercises the independent
        # semantic fence, not merely the content-digest mismatch.
        from api.services.rental_task_lifecycle import digest
        checkpoint = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == first['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        payload = __import__('copy').deepcopy(checkpoint.payload)
        payload['state']['continued_work'][0]['question']['payload_sha256'] = digest(changed)
        checkpoint.payload = payload
    message = '一个人住，预算最多1600。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1600}, 'reply': ''})
    response = post(agent, message, revision=first['preference_revision'])
    assert response.status_code == 200, response.text
    assert len(calls) == 1


def test_accepted_personal_mission_waits_for_readiness_and_keeps_original_goal_identity(agent, monkeypatch):  # noqa: F811
    from api.services import rental_task_lifecycle as lifecycle
    from api.services.rental_active_goals import active_goal_entries

    qualified_runtime(agent, monkeypatch)
    message = '帮我找两个房间，先问我最重要的一项。'
    agent.actions.append({'task_context': proposal('帮我找两个房间', requested_count=2), 'reply': '请问预算？'})
    first = post(agent, message)
    assert first.status_code == 200, first.text
    assert first.json()['conversation_agent']['tool_calls'] == 0
    with agent.factory() as session:
        old = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == first.json()['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        origin_id = old.payload['state']['continued_work'][0]['goal_id']
    seen = []
    original = lifecycle.next_required_action
    def compile_view(tools, **kwargs):
        seen.extend((entry.goal_id, entry.goal.kind, entry.goal.requested_count)
            for entry in active_goal_entries(tools) if entry.origin is not None)
        return original(tools, **kwargs)
    monkeypatch.setattr(lifecycle, 'next_required_action', compile_view)
    message = '一个人住，预算最多1600。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1600}, 'reply': ''})
    second = post(agent, message, revision=first.json()['preference_revision'])
    assert second.status_code == 200, second.text
    assert (origin_id, 'personal_comparison', 2) in seen
    assert not second.json().get('recommendation')
    with agent.factory() as session:
        current = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == second.json()['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        assert [g['kind'] for g in current.payload['state']['purpose']['goals']] == ['needs']
        assert any(item['goal_id'] == origin_id and item['status'] == 'partial'
            for item in current.payload['state']['completion'])


def test_party_answer_rolls_missing_budget_question_without_search_then_budget_continues(agent, monkeypatch):  # noqa: F811
    first, calls = first_browse(agent, monkeypatch)
    message = '先说明一个人住。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'occupants': 1}, 'reply': ''})
    party = post(agent, message, revision=first['preference_revision'])
    assert party.status_code == 200, party.text
    assert len(calls) == 1
    assert '预算' in party.json()['reply'], party.json()['reply']
    with agent.factory() as session:
        question = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == party.json()['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_progressive_question'))
        assert question is not None and question.payload['target_fields'] == ['budget.max_monthly_sgd']
    message = '月租最多1600。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'budget_ceiling_sgd': 1600}, 'reply': ''})
    budget = post(agent, message, revision=party.json()['preference_revision'])
    assert budget.status_code == 200, budget.text
    assert len(calls) == 2

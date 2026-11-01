"""Known invalid result is failed durably; unknown execution remains in doubt."""
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import postgres_engine  # noqa: F401
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.domain.conversation_agent import ConversationContext, SearchHomes
from api.domain.preferences import PreferenceState
from api.domain.rental_progressive import RentalTaskState
from api.persistence.models import (
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
)
from api.services.conversation_tools import ConversationTools
from api.services.rental_task_lifecycle import execute_node, restore_checkpoint
from api.services.workflows import RentalWorkflowService


def execution(agent):  # noqa: F811 - imported pytest fixture
    from test_rental_task_lifecycle import task
    message, mid = '请先浏览原始房源', uuid4().hex
    with agent.factory.begin() as session:
        run = RentalWorkflowService(session).start(user_id=USER_ID, task_id=agent.task,
            client_message_id=mid, request_hash=mid, expected_preference_revision=0,
            release_id=None, max_tool_calls=4, time_budget_ms=60000,
            lease_owner='observation-test', lease_seconds=60).run
        from api.domain.workflows import WorkflowPhase
        RentalWorkflowService(session).transition(run, WorkflowPhase.VALIDATING, reason='dedicated-result-contract')
        run_id = run.id
    def fresh():
        tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
            user_id=USER_ID, task_id=agent.task, message=message, message_id=mid,
            task_protocol='rental-task-context-v1')
        tools.task_state = RentalTaskState(owner_id=USER_ID, task_id=str(agent.task),
            run_id=str(run_id), message_id=mid, epoch=0, base_revision=0,
            purpose=task(message, 'source_browse'))
        return tools
    return fresh, {'session_factory': agent.factory, 'user_id': USER_ID, 'run_id': run_id,
        'lease_owner': 'observation-test', 'permissions': {'listing:search'}}


@pytest.mark.parametrize('damage', ['identity', 'row_uuid', 'owner', 'task', 'message', 'revision'])
def test_known_observation_failure_preserves_prior_result_and_commits_failed_node(
    agent, monkeypatch, damage,  # noqa: F811
):
    from test_advisor_ranking import inventory
    from test_rental_advice_delivery import fixture

    from api.domain.rental_decision import decision_evidence
    from api.services import rental_task_lifecycle as lifecycle

    fresh, arguments = execution(agent)
    tools, calls = fresh(), []
    _, row, _ = fixture()
    original_snapshot = lifecycle.observation_snapshot
    def snapshot(current):
        value = original_snapshot(current)
        if len(calls) == 2 and damage in {'owner', 'task', 'message', 'revision'}:
            key = {'owner': 'owner_id', 'task': 'task_id', 'message': 'message_id',
                'revision': 'base_revision'}[damage]
            value[key] = 99 if damage == 'revision' else 'not-the-current-owner-context'
        return value
    monkeypatch.setattr(lifecycle, 'observation_snapshot', snapshot)
    def execute(self, call, **kwargs):
        calls.append(call.offset)
        candidate = row
        if call.offset:
            proof = decision_evidence(row, self.state, owner_id=str(self.user_id),
                task_id=str(self.task_id), context_epoch=0, catalog_revision='test')
            candidate = row.model_copy(update={'candidate_assessment': proof,
                **({'description': 'altered after assessment'} if damage == 'identity' else {})})
        self.search_result = inventory(candidate)
        self.search_identity = 'provisional' if call.offset else 'valid-first'
        self.observed_listing_ids.add(candidate.listing_id)
        return {'status': 'succeeded', 'listings': [{'listing_id':
            'not-a-uuid' if call.offset and damage == 'row_uuid' else str(row.listing_id)}]}
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    first = SearchHomes(tool='listings.search')
    second = SearchHomes(tool='listings.search', offset=1)
    assert execute_node(tools=tools, call=first, **arguments)['status'] == 'succeeded'
    prior = tools.search_result
    result = execute_node(tools=tools, call=second, **arguments)
    assert result == {'status': 'failed', 'code': 'TASK.OBSERVATION_RESULT_INVALID'}
    assert tools.search_result == prior and tools.search_identity == 'valid-first'
    assert len(tools.sources) == len(tools.observations) == 1
    assert [node.status for node in tools.task_state.nodes] == ['succeeded', 'failed']
    with agent.factory() as session:
        rows = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == arguments['run_id']).order_by(RentalWorkflowToolRun.created_at)))
        assert [item.status for item in rows] == ['succeeded', 'failed']
        assert rows[1].error_code == 'TASK.OBSERVATION_RESULT_INVALID' and not rows[1].retryable
        assert not rows[1].result
        events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == arguments['run_id']).order_by(RentalWorkflowEvent.sequence)))
        assert sum(event.event_type == 'tool.succeeded' for event in events) == 1
        assert sum(event.event_type == 'tool.failed' for event in events) == 1
        run = session.get(RentalWorkflowRun, arguments['run_id'])
        assert run.tool_calls_used == 2
        last = [event for event in events if event.event_type == 'agent.rental_task_checkpoint'][-1]
        assert last.payload['tool_result_refs'] == [str(rows[0].id)]
    cold = fresh()
    with agent.factory.begin() as session:
        run = session.get(RentalWorkflowRun, arguments['run_id'])
        assert restore_checkpoint(session, RentalWorkflowService(session), run, cold)
    assert cold.search_result == prior and cold.search_identity == 'valid-first'
    assert len(cold.sources) == len(cold.observations) == 1
    assert execute_node(tools=cold, call=second, **arguments)['no_execution']
    assert calls == [0, 1]


def test_unknown_crash_after_reservation_is_not_reclassified_as_known_failure(agent, monkeypatch):  # noqa: F811
    fresh, arguments = execution(agent)
    tools, calls = fresh(), []
    def crash(self, call, **kwargs):
        calls.append(call.tool)
        raise RuntimeError('unobserved execution outcome')
    monkeypatch.setattr(ConversationTools, 'execute', crash)
    call = SearchHomes(tool='listings.search')
    with pytest.raises(RuntimeError, match='unobserved'):
        execute_node(tools=tools, call=call, **arguments)
    cold = fresh()
    with agent.factory.begin() as session:
        run = session.get(RentalWorkflowRun, arguments['run_id'])
        assert restore_checkpoint(session, RentalWorkflowService(session), run, cold)
        row = session.scalar(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == run.id))
        assert row.status == 'running' and not row.result and row.error_code is None
        assert run.tool_calls_used == 1
    assert cold.task_state.nodes[0].status == 'in_doubt'
    with pytest.raises(ValueError, match='PRIOR_CALL_IN_DOUBT'):
        execute_node(tools=cold, call=call, **arguments)
    assert calls == ['listings.search'] and not cold.observations


def test_rejected_preference_observation_cannot_commit_ghost_delta_in_finalization_or_replay(
    agent, monkeypatch,  # noqa: F811
):
    from test_conversation_agent_postgres import post
    from test_rental_task_lifecycle_v2_postgres import qualified_runtime
    from test_task_purpose_v2_binding import proposal

    from api.persistence.models import UserTask
    from api.services import rental_task_lifecycle as lifecycle

    qualified_runtime(agent, monkeypatch)
    original_snapshot = lifecycle.observation_snapshot
    observed_staging = []
    def invalid_snapshot(tools):
        snapshot = original_snapshot(tools)
        observed_staging.append(tools.state.model_dump(mode='json'))
        snapshot['owner_id'] = 'not-the-owned-principal'
        return snapshot
    monkeypatch.setattr(lifecycle, 'observation_snapshot', invalid_snapshot)
    message = '一个人住，预算最多1200。先保存条件。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1200}, 'reply': ''})
    from api.llm.contracts import LLMErrorCode, LLMRuntimeError
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT) for _ in range(3)])
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert observed_staging and observed_staging[0]['values']
    assert body['preference_state']['values'] == []
    with agent.factory() as session:
        task_row = session.get(UserTask, agent.task)
        assert task_row.preference_state['values'] == []
        assert task_row.preference_revision == body['preference_state']['revision']
        rows = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert len(rows) == 1 and rows[0].status == 'failed'
        assert rows[0].error_code == 'TASK.OBSERVATION_RESULT_INVALID'
        checkpoint = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        assert checkpoint.payload['draft_patch']['operations'] == []
        assert checkpoint.payload['draft_profile'] is None
        assert checkpoint.payload['draft_notes'] == []
    model_calls = len(agent.calls)
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['preference_state']['values'] == []
    assert len(agent.calls) == model_calls and len(observed_staging) == 1

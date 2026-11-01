"""An owned workflow lease must not carry another request's early effects."""
from dataclasses import replace
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import postgres_engine  # noqa: F401
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.domain.workflows import WorkflowConflictError
from api.llm.contracts import ModelEndpoint
from api.llm.releases import ResolvedAgentRelease
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowRun, UserTask
from api.services.rental_preferences import RentalPreferenceService
from api.services.rental_task_lifecycle import run_task_turn
from api.services.workflows import RentalWorkflowService


@pytest.mark.parametrize('fault', ['message_id', 'raw_message', 'prepared_hash',
    'prepared_revision', 'stored_hash', 'stored_revision', 'current_revision'])
def test_mismatched_request_rejected_before_any_early_effect(agent, fault):  # noqa: F811
    mid, message = uuid4().hex, '现在暂停找房和路线。'
    with agent.factory.begin() as session:
        prepared = RentalPreferenceService(session).prepare(user_id=USER_ID,
            task_id=agent.task, client_message_id=mid, base_revision=0, message=message)
        run = RentalWorkflowService(session).start(user_id=USER_ID, task_id=agent.task,
            client_message_id=mid, request_hash=prepared.request_hash, expected_preference_revision=0,
            release_id=None, max_tool_calls=4, time_budget_ms=40000,
            lease_owner='binding-test', lease_seconds=60).run
        run_id = run.id
        if fault == 'stored_hash':
            run.request_hash = 'f' * 64
        elif fault == 'stored_revision':
            run.expected_preference_revision = 1
        elif fault == 'current_revision':
            task = session.get(UserTask, agent.task)
            task.preference_revision = 1
            task.preference_state = prepared.state.model_copy(update={'revision': 1}).model_dump(mode='json')
        baseline = (run.phase, run.tool_calls_used, run.deadline_at,
                    run.status, run.lease_owner, run.lease_expires_at)
        baseline_events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run_id).order_by(RentalWorkflowEvent.sequence)))
        baseline_event_ids = [row.id for row in baseline_events]
    if fault == 'message_id':
        mid = uuid4().hex
    elif fault == 'raw_message':
        message += '只保存，不作其他操作。'
    elif fault == 'prepared_hash':
        prepared = replace(prepared, request_hash='0' * 64)
    elif fault == 'prepared_revision':
        prepared = replace(prepared, state=prepared.state.model_copy(update={'revision': 1}))
    release = ResolvedAgentRelease(id=None, label='no-provider', protocol_version='test',
        primary=ModelEndpoint('openai', 'http://127.0.0.1:1', 'scripted', '', None),
        fallback=None, behavior={}, policy={'conversation_task_context_version': 'rental-task-context-v2'},
        managed=False)
    def forbidden(*args, **kwargs):
        raise AssertionError('Run binding must reject before model construction')
    with pytest.raises(WorkflowConflictError, match='TASK.RUN_'):
        run_task_turn(session_factory=agent.factory, runtime_class=forbidden, release=release,
            prepared=prepared, user_id=USER_ID, task_id=agent.task,
            message_id=mid, message=message, run_id=run_id, lease_owner='binding-test',
            permissions={'listing:search'})
    with agent.factory() as session:
        run = session.get(RentalWorkflowRun, run_id)
        assert (run.phase, run.tool_calls_used, run.deadline_at,
                run.status, run.lease_owner, run.lease_expires_at) == baseline
        assert [row.id for row in session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run_id).order_by(RentalWorkflowEvent.sequence))] == baseline_event_ids

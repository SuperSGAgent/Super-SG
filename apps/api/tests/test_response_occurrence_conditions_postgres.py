"""Actual committed speech-act rejection, cold read and replay; fake transport."""
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_owned_conversational_completion_postgres import (
    cold_process_state,
    paused_baseline,
)
from test_rental_task_lifecycle_v2_postgres import events_for, qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.persistence.models import RentalWorkflowToolRun
from api.services.conversation_context import load_conversation_context
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize('native', [False, True])
@pytest.mark.parametrize('message,allowed', [
    ('如果房源允许炒菜，就详细解释为什么选择它。', False),
    ('If the room allows cooking, clearly explain why it fits.', False),
    ('不要再详细解释为什么选择它。', False),
    ('Do not clearly explain why it fits.', False),
    ('如果资料不足，就详细解释缺什么。', True),
    ('If you can, please explain why.', True),
])
def test_response_scope_cannot_create_tools_or_change_paused_needs(
        agent, monkeypatch, native, message, allowed):  # noqa: F811
    qualified_runtime(agent, monkeypatch, native=native)
    revision, values = paused_baseline(agent, monkeypatch)
    calls = []

    def no_execution(self, call, **kwargs):
        calls.append(call.tool)
        raise AssertionError('Communication proof is not tool permission')

    monkeypatch.setattr(ConversationTools, 'execute', no_execution)
    action = {'task_context': proposal(message, 'factual'),
        'reply': '信息不足时应核对缺少的资料，不能当作已经完成比较。'}
    agent.actions.extend([action] * 4)
    mid = uuid4().hex
    response = post(agent, message, revision=revision, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert not calls
    errors = body['conversation_agent']['errors']
    used = len(agent.calls)
    assert 1 <= used <= 4
    events = events_for(agent, body)
    visible = [event.payload for event in events
               if event.event_type == 'agent.task_visible_proposal']
    checkpoints = [event.payload['state'] for event in events
                   if event.event_type == 'agent.rental_task_checkpoint']
    if allowed:
        assert used == 1 and body['reply'] == action['reply']
        assert not errors and len(visible) == 1
        assert visible[0]['status'] == 'accepted'
        assert checkpoints[-1]['purpose']['goals'][0]['kind'] == 'factual'
    else:
        # V2 wraps binder rejection in its malformed-understanding transport
        # code. The exact semantic issue lives in the committed proposal event.
        assert used == 4
        assert errors == ['LLM.MALFORMED_RESPONSE'] * used + ['TASK.UNACCEPTED_UNDERSTANDING']
        assert len(visible) == used
        assert all(value['status'] == 'rejected' and value['issues'] == [{
            'path': 'task_context.goals.0.quote',
            'reason': 'TASK.PURPOSE_NOT_CURRENT_USER_REQUEST',
        }] for value in visible)
        assert checkpoints and all(value['purpose'] is None for value in checkpoints)
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert context.search_paused and context.preferences.values == values
        assert not list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
    cold_process_state(agent, paused=True, values=values)
    replay = post(agent, message, revision=revision, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == used

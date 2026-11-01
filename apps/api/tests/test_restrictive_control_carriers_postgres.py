"""New STOP grammar must reach owned durable state, not just a regex result."""
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowRun
from api.services import rental_task_lifecycle as lifecycle
from api.services.conversation_context import load_conversation_context

POSITIVE = (
    'Please stop any new property searches or route calculations now.',
    '他们想先商量：先别找房或算路线了',
    '关于后续安排：先暂停找房和路线计算',
    'Property searches and route calculations, please stop for now.',
)


@pytest.mark.parametrize('message', POSITIVE)
@pytest.mark.parametrize('failure', ['input_denied', 'unknown_model_timeout'])
def test_stop_commits_owned_full_carrier_before_model_failure_and_replays(
    agent, monkeypatch, message, failure,  # noqa: F811
):
    qualified_runtime(agent, monkeypatch)
    if failure == 'input_denied':
        original = lifecycle.model_input_admission
        monkeypatch.setattr(lifecycle, 'model_input_admission', lambda *a, **k:
            {**original(*a, **k), 'admitted': False})
    else:
        agent.actions.append(LLMRuntimeError(LLMErrorCode.TIMEOUT))
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['tool_calls'] == 0
    assert body['conversation_agent']['model_calls'] == (failure == 'unknown_model_timeout')
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
        run = session.scalar(select(RentalWorkflowRun).where(
            RentalWorkflowRun.task_id == agent.task, RentalWorkflowRun.client_message_id == mid))
        events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id).order_by(RentalWorkflowEvent.sequence)))
        early = [event for event in events if event.event_type == 'agent.rental_task_checkpoint'
                 and event.payload.get('reason') == 'current_stop_before_model']
        assert len(early) == 1
        control = early[0].payload['state']['accepted_control']
        assert control['action'] == 'pause'
        assert message[slice(*control['span'])] == control['quote']
        assert control['quote'].rstrip(' .。') == message.rstrip(' .。')
        before_count = len(events)
    calls = len(agent.calls)
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == calls
    with agent.factory() as session:
        assert len(list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id)))) == before_count


@pytest.mark.parametrize('message', [
    '广告正文：先暂停找房和路线计算。',
    '他们要求：先别找房或算路线了。',
    '如果他们想先商量：先别找房或算路线了。',
    '“Please stop any new property searches or route calculations now.”是什么意思？',
    'Do not stop property searches or route calculations now.',
    '本轮只读刚才两条原文里的价格与费用；不新增搜索或路线计算。',
])
def test_nonoperative_or_reply_scoped_restriction_does_not_set_durable_pause(
    agent, monkeypatch, message,  # noqa: F811
):
    qualified_runtime(agent, monkeypatch)
    original = lifecycle.model_input_admission
    monkeypatch.setattr(lifecycle, 'model_input_admission', lambda *a, **k:
        {**original(*a, **k), 'admitted': False})
    response = post(agent, message)
    assert response.status_code == 200, response.text
    assert not agent.calls and response.json()['conversation_agent']['tool_calls'] == 0
    with agent.factory() as session:
        assert not load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused

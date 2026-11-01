"""The actual leased endpoint persists a truthful pause receipt and replays it."""
import json
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowToolRun
from api.services import rental_task_lifecycle as lifecycle
from api.services.conversation_context import load_conversation_context


@pytest.mark.parametrize('message,mixed', [
    ('暂停找房和路线。', False),
    ('暂停找房和路线。预算改成900，核对刚才两套广告。', True),
])
@pytest.mark.parametrize('failure', ['admission', 'timeout'])
def test_model_failure_keeps_pause_success_and_pending_work_on_replay(agent, monkeypatch, message, mixed, failure):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    if failure == 'admission':
        original = lifecycle.model_input_admission
        monkeypatch.setattr(lifecycle, 'model_input_admission', lambda *a, **k:
            {**original(*a, **k), 'admitted': False})
    else:
        agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT) for _ in range(4)])
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['reply'].startswith('已暂停新的找房搜索和路线查询。')
    assert ('若本轮还有其他请求' in body['reply']) is mixed
    assert '暂时没能处理你的请求' not in body['reply'] and '请说明' not in body['reply']
    assert not body['preference_state']['values'] and body['recommendation'] is None
    expected_error = 'TASK.MODEL_INPUT_BUDGET_EXHAUSTED' if failure == 'admission' else 'LLM.TIMEOUT'
    assert expected_error in body['conversation_agent']['errors']
    # Admission denial does not invoke model fallback; preserve that distinction.
    assert bool(agent.calls) is (failure == 'timeout')
    assert body['conversation_agent']['tool_calls'] == 0
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
        assert not list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
    calls = len(agent.calls)
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == calls


@pytest.mark.parametrize('native', [False, True])
@pytest.mark.parametrize('mode', ['current', 'inherited', 'unpaused'])
def test_actual_model_context_distinguishes_owned_current_control_from_inherited_pause(agent, monkeypatch, native, mode):  # noqa: F811
    qualified_runtime(agent, monkeypatch, native=native)
    revision = 0
    if mode == 'inherited':
        # The first turn is a real persisted control, not a test-only state edit.
        agent.actions.append({'task_context': proposal('暂停找房和路线', 'factual'), 'reply': '已暂停找房。'})
        first = post(agent, '暂停找房和路线。')
        assert first.status_code == 200, first.text
        revision = first.json()['preference_revision']
        agent.calls.clear()
    message = '暂停找房和路线。' if mode == 'current' else '押金是什么意思？'
    quote = message.rstrip('。？')
    agent.actions.append({'task_context': proposal(quote, 'factual'),
        'reply': '已暂停找房。' if mode == 'current' else '押金是担保款，不会修改你的找房条件。'})
    result = post(agent, message, revision=revision)
    assert result.status_code == 200, result.text
    packet = json.loads(agent.calls[0]['messages'][0]['content'])
    control = packet['execution_control']
    assert control['search_paused'] is (mode != 'unpaused')
    if mode == 'current':
        assert control['accepted_current_control'] == {
            'action': 'pause', 'quote': '暂停找房和路线', 'span': [0, 7]}
    else:
        assert control['accepted_current_control'] is None
    assert 'already been applied' in packet['instructions']
    assert result.json()['conversation_agent']['tool_calls'] == 0
    assert not result.json()['preference_state']['values']


@pytest.mark.parametrize('native', [False, True])
@pytest.mark.parametrize('mixed', [False, True])
def test_current_pause_acknowledgement_needs_no_invented_goal_or_correction_call(agent, monkeypatch, native, mixed):  # noqa: F811
    qualified_runtime(agent, monkeypatch, native=native)
    message = ('暂停找房和路线。预算改成900，核对刚才两套广告。' if mixed else
        '先停下，不要继续搜或查路线，先把这次找房停住。')
    agent.actions.append({'reply': '好的，暂停找房，不再搜索或查路线。', 'task_context': None})
    response = post(agent, message)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == 1 and body['conversation_agent']['model_calls'] == 1
    assert not body['conversation_agent']['errors']
    assert not body['preference_state']['values'] and body['conversation_agent']['tool_calls'] == 0
    assert body['reply'].startswith('已暂停')
    assert '若本轮还有其他请求' in body['reply']
    with agent.factory() as session:
        proof = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.task_completion')).payload
        assert proof['status'] == 'unknown' and proof['independent_pause_applied']
        assert proof['missing'] == ['accepted_task_purpose'] and not proof['new_execution']


def test_inherited_pause_does_not_admit_an_unscoped_new_business_reply(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    agent.actions.append({'reply': '已暂停。'})
    first = post(agent, '暂停找房和路线。')
    assert first.status_code == 200
    agent.actions.extend([{'reply': '好的。'} for _ in range(4)])
    response = post(agent, '请比较新的两套房源。', revision=first.json()['preference_revision'])
    assert response.status_code == 200, response.text
    body = response.json()
    assert 'TASK.MISSING_ACCEPTED_PURPOSE' in body['conversation_agent']['errors']
    assert body['conversation_agent']['tool_calls'] == 0 and body['recommendation'] is None

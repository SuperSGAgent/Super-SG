"""One existing-budget presentation correction; no new goals, writes or I/O."""
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_core38_answer_price_scope import factual_tools
from test_core42_saved_budget_acknowledgement import with_budget
from test_original_compositional_need_grammar_postgres import (
    actual_responses,
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_rental_task_lifecycle_v2_postgres import events_for, qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun, UserTask
from api.routes import rental_chat
from api.services.conversation_context import load_conversation_context
from api.services.conversation_tools import ConversationTools


def originals():
    fixtures = Path(__file__).parent / 'fixtures'
    first = json.loads((fixtures / 'original_factual_price_rejection_C23.json').read_text())
    saved = json.loads((fixtures / 'original_hypothetical_budget_reply.json').read_text())
    return first, saved


def unsupported_first_and_saved():
    """Independent actual-offer counterexample; original C23 bytes stay intact."""
    fixtures = Path(__file__).parent / 'fixtures'
    first = json.loads((fixtures / 'unsupported_factual_offer_review_guard.json').read_text())
    _, saved = originals()
    return first, saved


def runtime(agent, monkeypatch, transport, *, first_input_tokens=8000):  # noqa: F811
    if transport == 'responses':
        actual_responses(agent, monkeypatch)
    else:
        qualified_runtime(agent, monkeypatch, native=transport == 'native')
    if transport == 'native':
        class NativeRuntime:
            def __init__(self, release):
                pass
            def generate_tools(self, **kwargs):
                agent.calls.append(kwargs)
                names = [t['function']['name'] for t in kwargs['tools']]
                assert names == (['understand_task'] if len(agent.calls) == 1 else ['respond'])
                assert kwargs['max_output_tokens'] == 800
                value = agent.actions.pop(0)
                if isinstance(value, Exception):
                    raise value
                content = {'role': 'assistant', 'tool_calls': [{'id': f'call-{len(agent.calls)}',
                    'type': 'function', 'function': {'name': names[0],
                    'arguments': json.dumps(value, ensure_ascii=False)}}]}
                return SimpleNamespace(generation=GenerationResult(
                    content=json.dumps(content, ensure_ascii=False), model='offline-native',
                    usage=GenerationUsage(input_tokens=first_input_tokens if len(agent.calls) == 1 else 8000,
                        output_tokens=100, total_tokens=(first_input_tokens if len(agent.calls) == 1 else 8000) + 100)))
        monkeypatch.setattr(rental_chat, 'AgentRuntime', NativeRuntime)


@pytest.mark.parametrize('transport', ['json', 'native', 'responses'])
@pytest.mark.parametrize('valid', [True, False])
def test_mixed_review_freezes_housing_and_survives_cold_replay(agent, monkeypatch, transport, valid):  # noqa: F811
    runtime(agent, monkeypatch, transport)
    message = '请帮我找房。请解释月租与押金的区别。'
    first = {'task_context': {'version': 'rental-task-context-v2', 'goals': [
        {'kind': 'personal_comparison', 'actor': 'current_user', 'modality': 'request', 'quote': '请帮我找房'},
        {'kind': 'factual', 'actor': 'current_user', 'modality': 'request', 'quote': '请解释月租与押金的区别'},
    ]}, 'reply': '这间房每月700新元。'}
    repaired = '月租是按月支付的居住费用，押金是按合同保管的履约保证金。'
    agent.actions.extend([first, {'reply': repaired if valid else first['reply'], 'intent': 'advise'},
        {'reply': 'FORBIDDEN THIRD ATTEMPT'}])
    def no_work(*args, **kwargs):
        raise AssertionError('Missing housing intake and factual review cannot execute tools')
    monkeypatch.setattr(ConversationTools, 'execute', no_work)
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == 2 and len(agent.actions) == 1
    assert (repaired in body['reply']) == valid
    assert first['reply'] not in body['reply']
    assert body['conversation_agent']['review_status'] == ('revised' if valid else 'failed')
    events = events_for(agent, body)
    assert len([e for e in events if e.event_type == 'agent.factual_answer_review_prepared']) == 1
    completion = next(e.payload for e in events if e.event_type == 'agent.task_completion')
    assert completion['status'] == 'partial'
    with agent.factory() as session:
        assert not list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
        turn = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
        assert turn.assistant_reply == body['reply']
    replay = post(agent, message, message_id=mid)
    assert replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    assert len(agent.calls) == 2


@pytest.mark.parametrize('transport', ['json', 'native', 'responses'])
def test_unsupported_offer_is_repaired_once_with_same_needs_and_replay(agent, monkeypatch, transport):  # noqa: F811
    runtime(agent, monkeypatch, transport)
    first, saved = unsupported_first_and_saved()
    state = with_budget(factual_tools(), saved['accepted_budget']).state.model_copy(update={'revision': 1})
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = state.model_dump(mode='json')
        task.preference_revision = 1
    def no_work(*args, **kwargs):
        raise AssertionError('Factual answer repair cannot authorize tools or writes')
    monkeypatch.setattr(ConversationTools, 'execute', no_work)
    agent.actions.extend([
        {'task_context': first['task_context'], 'reply': first['reply']},
        {'reply': saved['proposal']['reply'], 'intent': 'advise'},
    ])
    mid = uuid4().hex
    response = post(agent, saved['message'], revision=1, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['reply'] == saved['proposal']['reply'], body
    assert len(agent.calls) == 2
    assert body['preference_state']['values'] == state.model_dump(mode='json')['values']
    assert body['conversation_agent']['review_status'] == 'revised'
    events = events_for(agent, body)
    assert len([e for e in events if e.event_type == 'agent.factual_answer_review_prepared']) == 1
    completion = next(e.payload for e in events if e.event_type == 'agent.task_completion')
    assert completion['status'] == 'delivered' and not completion['delivery_rejection']
    admissions = [e.payload for e in events if e.event_type == 'agent.model_input_admitted']
    assert len(admissions) == 2 and admissions[1]['spent_actual'] > 0
    assert admissions[1]['spent_actual'] + admissions[1]['total_planned_bound'] <= 40000
    with agent.factory() as session:
        assert not list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
        turn = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
        assert turn.assistant_reply == body['reply']
    replay = post(agent, saved['message'], revision=1, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == 2
    assert [e.id for e in events] == [e.id for e in events_for(agent, body)]


@pytest.mark.parametrize('transport', ['native', 'responses'])
@pytest.mark.parametrize('case', ['price', 'needs', 'context', 'ids'])
def test_invalid_repair_is_terminal_without_another_plan_or_provider_attempt(agent, monkeypatch, transport, case):  # noqa: F811
    runtime(agent, monkeypatch, transport)
    first, saved = unsupported_first_and_saved()
    state = with_budget(factual_tools(), 2100).state.model_copy(update={'revision': 1})
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = state.model_dump(mode='json')
        task.preference_revision = 1
    def no_work(*args, **kwargs):
        raise AssertionError('A rejected presentation cannot acquire tool or write permission')
    monkeypatch.setattr(ConversationTools, 'execute', no_work)
    invalid = {'price': {'reply': '这间房月租2100新币，已经确认适合你。'},
        'needs': {'reply': '已保存2400预算。', 'changes': {}},
        'context': {'reply': '需求不变。', 'task_context': None},
        'ids': {'reply': '需求不变。', 'listing_ids': []}}[case]
    agent.actions.extend([{'task_context': first['task_context'], 'reply': first['reply']},
        invalid, {'reply': 'UNAUTHORIZED THIRD PROVIDER CALL'}])
    mid = uuid4().hex
    response = post(agent, saved['message'], revision=1, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['reply'] != invalid['reply'] and len(agent.calls) == 2
    assert len(agent.actions) == 1
    assert body['preference_state']['values'] == state.model_dump(mode='json')['values']
    assert body['conversation_agent']['review_status'] == 'failed'
    events = events_for(agent, body)
    assert len([e for e in events if e.event_type == 'agent.factual_answer_review_prepared']) == 1
    completion = next(e.payload for e in events if e.event_type == 'agent.task_completion')
    assert completion['status'] == 'partial'
    with agent.factory() as session:
        assert not list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert session.get(UserTask, agent.task).preference_state['values'] == state.model_dump(mode='json')['values']
    replay = post(agent, saved['message'], revision=1, message_id=mid)
    assert replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    assert len(agent.calls) == 2 and len(agent.actions) == 1


def test_provider_timeout_keeps_one_review_attempt_and_inert_replay(agent, monkeypatch):  # noqa: F811
    runtime(agent, monkeypatch, 'native')
    first, saved = unsupported_first_and_saved()
    state = with_budget(factual_tools(), 2100).state.model_copy(update={'revision': 1})
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = state.model_dump(mode='json')
        task.preference_revision = 1
    agent.actions.extend([{'task_context': first['task_context'], 'reply': first['reply']},
        LLMRuntimeError(LLMErrorCode.TIMEOUT), {'reply': 'THIRD CALL MUST NOT HAPPEN'}])
    mid = uuid4().hex
    response = post(agent, saved['message'], revision=1, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == 2 and len(agent.actions) == 1
    assert body['conversation_agent']['review_status'] == 'failed'
    assert body['preference_state']['values'] == state.model_dump(mode='json')['values']
    replay = post(agent, saved['message'], revision=1, message_id=mid)
    assert replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    assert len(agent.calls) == 2


def test_cumulative_input_budget_blocks_review_before_second_provider_call(agent, monkeypatch):  # noqa: F811
    runtime(agent, monkeypatch, 'native', first_input_tokens=35000)
    first, saved = unsupported_first_and_saved()
    state = with_budget(factual_tools(), 2100).state.model_copy(update={'revision': 1})
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = state.model_dump(mode='json')
        task.preference_revision = 1
    agent.actions.extend([{'task_context': first['task_context'], 'reply': first['reply']},
        {'reply': 'MUST NOT CALL PROVIDER AGAIN WITHOUT INPUT BUDGET'}])
    mid = uuid4().hex
    response = post(agent, saved['message'], revision=1, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == 1 and len(agent.actions) == 1
    assert body['conversation_agent']['review_status'] == 'failed'
    assert body['preference_state']['values'] == state.model_dump(mode='json')['values']
    rejected = [e.payload for e in events_for(agent, body) if e.event_type == 'agent.model_input_rejected']
    assert len(rejected) == 1
    assert rejected[0]['spent_actual'] == 35100
    assert rejected[0]['spent_actual'] + rejected[0]['total_planned_bound'] > 40000
    replay = post(agent, saved['message'], revision=1, message_id=mid)
    assert replay.json()['replayed'] and len(agent.calls) == 1

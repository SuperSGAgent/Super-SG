"""Actual HTTP/compiler/writer, both transports, cold state and no-I/O replay."""
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_original_compositional_need_grammar_postgres import (
    actual_responses,
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_rental_task_lifecycle_v2_postgres import (
    events_for,
    install_inventory_io,
    qualified_runtime,
)
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.llm.contracts import GenerationUsage
from api.persistence.models import RentalWorkflowToolRun
from api.routes import rental_chat
from api.services.conversation_context import load_conversation_context


@pytest.mark.parametrize('transport', ['json', 'native', 'responses'])
@pytest.mark.parametrize('known_budget', [False, True])
def test_required_argument_uses_actual_model_then_canonical_writer_and_search(agent, monkeypatch, transport, known_budget):  # noqa: F811
    native = transport == 'native'
    if transport == 'responses':
        actual_responses(agent, monkeypatch)
        runtime = rental_chat.AgentRuntime
        class CountedRuntime:
            def __init__(self, release): self.delegate = runtime(release)
            def generate_structured(self, **kwargs):
                generated = self.delegate.generate_structured(**kwargs)
                if len(agent.calls) == 1:
                    generated = replace(generated, generation=replace(generated.generation,
                        usage=GenerationUsage(input_tokens=8000, output_tokens=104, total_tokens=8104)))
                return generated
        monkeypatch.setattr(rental_chat, 'AgentRuntime', CountedRuntime)
    else:
        qualified_runtime(agent, monkeypatch, native=native)
    _, calls, _ = install_inventory_io(agent, monkeypatch)
    budget = '预算每月1900' if known_budget else '预算还没决定'
    message = f'请实际查房比较，一个人住，在NUS上学，{budget}。'
    agent.actions.extend([
        {'task_context': proposal('请实际查房比较', 'personal_comparison'),
            'changes': {'occupants': 1, 'school': 'NUS'}, 'reply': ''},
        {'changes': {'budget_ceiling_sgd': 1900} if known_budget else {}},
    ])
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == 2, body
    second = agent.calls[1]
    if not native:
        assert set(second['response_model'].model_fields) == {'changes'}
    else:
        assert set(second['tools'][0]['function']['parameters']['properties']) == {'changes'}
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    assert values['household.occupants'] == 1
    if known_budget:
        assert values['budget.max_monthly_sgd'] == 1900
        assert calls.count('listings.search') == 1
    else:
        assert 'budget.max_monthly_sgd' not in values
        assert 'listings.search' not in calls and 'places.lookup' not in calls
    with agent.factory() as session:
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
        rows = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert all(row.status == 'succeeded' for row in rows)
        assert sum(row.tool_name == 'preferences.propose' for row in rows) == (2 if known_budget else 1)
    events = [e.id for e in events_for(agent, body)]
    if transport == 'responses':
        admissions = [e.payload for e in events_for(agent, body) if e.event_type == 'agent.model_input_admitted']
        assert admissions[1]['spent_actual'] == 8104
        assert admissions[1]['total_planned_bound'] + 8104 <= 40000
    before = deepcopy((len(agent.calls), calls))
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply']
    assert (len(agent.calls), calls) == before
    assert [e.id for e in events_for(agent, body)] == events

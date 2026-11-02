"""Original C30 factual explanation reaches HTTP and cold storage unchanged."""
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_core38_answer_price_scope import factual_tools
from test_core42_saved_budget_acknowledgement import with_budget
from test_factual_answer_repair_postgres import originals, runtime
from test_factual_budget_source_disclaimer import original
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_rental_task_lifecycle_v2_postgres import events_for
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun, UserTask
from api.services.conversation_context import load_conversation_context
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize('transport', ['json', 'native', 'responses'])
@pytest.mark.parametrize('original_case', ['C30', 'C23'])
def test_original_factual_hypothetical_budget_delivered_without_work_and_replay(agent, monkeypatch, transport, original_case):  # noqa: F811
    runtime(agent, monkeypatch, transport)
    value = original()
    if original_case == 'C23':
        first, saved = originals()
        value = {'message': saved['message'], 'accepted_budget': saved['accepted_budget'],
            'proposals': [{'task_context': first['task_context'], 'reply': first['reply']}]}
    state = with_budget(factual_tools(), value['accepted_budget']).state.model_copy(update={'revision': 1})
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = state.model_dump(mode='json')
        task.preference_revision = 1

    def no_work(*args, **kwargs):
        raise AssertionError('Factual hypothetical explanation authorizes no tool or preference write')

    monkeypatch.setattr(ConversationTools, 'execute', no_work)
    agent.actions.append(value['proposals'][0])
    mid = uuid4().hex
    response = post(agent, value['message'], revision=1, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['reply'] == value['proposals'][0]['reply']
    assert body['conversation_agent']['final_answer_valid'] and len(agent.calls) == 1
    assert body['conversation_agent']['review_status'] == 'not_required'
    assert body['preference_state']['values'] == state.model_dump(mode='json')['values']
    events = events_for(agent, body)
    assert not any(e.event_type == 'agent.factual_answer_review_prepared' for e in events)
    completion = next(e.payload for e in events if e.event_type == 'agent.task_completion')
    assert completion['status'] == 'delivered' and not completion['delivery_rejection']
    with agent.factory() as session:
        assert not list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
        turn = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
        assert turn.assistant_reply == value['proposals'][0]['reply']
    replay = post(agent, value['message'], revision=1, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == 1
    assert [e.id for e in events] == [e.id for e in events_for(agent, body)]

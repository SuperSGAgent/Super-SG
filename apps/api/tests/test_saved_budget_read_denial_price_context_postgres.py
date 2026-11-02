"""Actual finalizer, unchanged needs, cold SQL read and inert request replay."""
import json
from pathlib import Path
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_core38_answer_price_scope import factual_tools
from test_core42_saved_budget_acknowledgement import with_budget
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_rental_task_lifecycle_v2_postgres import events_for, qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun, UserTask
from api.services.conversation_context import load_conversation_context
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize('native', [False, True])
def test_original_hypothetical_factual_reply_survives_finalizer_cold_and_replay(agent, monkeypatch, native):  # noqa: F811
    qualified_runtime(agent, monkeypatch, native=native)
    original = json.loads((Path(__file__).parent / 'fixtures/original_hypothetical_budget_reply.json').read_text())
    state = with_budget(factual_tools(), original['accepted_budget']).state.model_copy(update={'revision': 1})
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = state.model_dump(mode='json')
        task.preference_revision = 1
    def no_work(*args, **kwargs):
        raise AssertionError('Hypothetical discussion grants no tool or write authority')
    monkeypatch.setattr(ConversationTools, 'execute', no_work)
    agent.actions.append(original['proposal'])
    mid = uuid4().hex
    response = post(agent, original['message'], revision=1, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['reply'] == original['proposal']['reply']
    assert body['preference_state']['values'] == state.model_dump(mode='json')['values']
    assert body['conversation_agent']['final_answer_valid']
    assert not body['conversation_agent']['errors']
    assert len(agent.calls) == 1
    events = events_for(agent, body)
    completion = next(e.payload for e in events if e.event_type == 'agent.task_completion')
    assert completion['status'] == 'delivered' and not completion['delivery_rejection']
    with agent.factory() as session:
        assert not list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
        turn = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
        assert turn.assistant_reply == body['reply']
    replay = post(agent, original['message'], revision=1, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply']
    assert replay.json()['preference_state'] == body['preference_state']
    assert len(agent.calls) == 1 and [e.id for e in events] == [e.id for e in events_for(agent, body)]

"""The actual merged third-turn shape keeps one original owned source."""
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_composed_source_response_occurrences import MERGED
from test_conditional_source_content_response import ORIGINAL
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_rental_task_lifecycle_v2_postgres import events_for
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_note_model_readview_postgres import (
    test_complete_original_followup_keeps_notes_and_cold_source_scope_without_new_discovery as prior_source_followup,
)

from api.persistence.models import (
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowToolRun,
)
from api.services.conversation_context import load_conversation_context

QUANTITY = '它的押金多少？'


@pytest.mark.parametrize('message,quote,expected_span', [
    (ORIGINAL, MERGED, [7, 63]),
    (QUANTITY, QUANTITY, [0, len(QUANTITY)]),
])
def test_actual_merged_third_turn_shape_keeps_one_owned_source_cold_and_replay(
        agent, monkeypatch, message, quote, expected_span):  # noqa: F811
    prior_source_followup(agent, monkeypatch)
    with agent.factory() as session:
        prior = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.task_id == agent.task).order_by(RentalPreferenceTurn.sequence.desc()))
        previous = prior.response_payload
        selected = previous['advisor']['candidate_ids'][0]
    # Original natural-model quote/kind/grouping, using the fixture's owned ID.
    # This is controlled transport, not a second live attempt at the failed run.
    agent.actions.append({'reply': '', 'task_context': {
        'version': 'rental-task-context-v2', 'control': 'unchanged',
        'goals': [{'kind': 'source_inspection', 'actor': 'current_user', 'modality': 'request',
            'quote': quote, 'listing_ids': [selected], 'original_text': True}]}})
    mid = uuid4().hex
    response = post(agent, message, revision=previous['preference_state']['revision'], message_id=mid)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['conversation_agent']['final_answer_valid'], result
    assert not result['conversation_agent']['errors'], result
    assert result['advisor']['candidate_ids'] == [selected]
    assert result['preference_state']['revision'] == previous['preference_state']['revision'] + 1
    assert {k: v for k, v in result['preference_state'].items() if k != 'revision'} == {
        k: v for k, v in previous['preference_state'].items() if k != 'revision'}
    assert '1200' in result['reply'] and 'No smoking' in result['reply']
    with agent.factory() as session:
        reads = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == result['workflow_run_id'])))
        assert [r.tool_name for r in reads] == ['listings.detail']
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.search_paused is False
        saved = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.workflow_run_id == result['workflow_run_id']))
        assert saved.user_message == message and saved.assistant_reply == result['reply']
        assert saved.response_payload['conversation_agent']['notes'] == previous['conversation_agent']['notes']
        checkpoints = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == result['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')))
        accepted = [e.payload['state']['purpose'] for e in checkpoints if e.payload['state'].get('purpose')]
        assert accepted and all(p['goals'][0]['span'] == expected_span for p in accepted)
        assert all(p['goals'][0]['listing_ids'] == [selected] for p in accepted)
    counts = len(agent.calls), [e.id for e in events_for(agent, result)]
    replay = post(agent, message, revision=previous['preference_state']['revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == result['reply']
    assert counts == (len(agent.calls), [e.id for e in events_for(agent, result)])

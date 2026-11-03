"""Full original third turn after an owned first-ad follow-up, with cold replay."""
from uuid import uuid4

from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conditional_source_content_response import CONDITION, ORIGINAL
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_rental_task_lifecycle_v2_postgres import events_for
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_note_model_readview_postgres import (
    test_complete_original_followup_keeps_notes_and_cold_source_scope_without_new_discovery as prior_source_followup,
)

from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun
from api.services.conversation_context import load_conversation_context


def test_complete_original_conditional_source_response_keeps_ownership_pause_and_replay(agent, monkeypatch):  # noqa: F811
    prior_source_followup(agent, monkeypatch)
    with agent.factory() as session:
        before = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.task_id == agent.task).order_by(RentalPreferenceTurn.sequence.desc()))
        previous = before.response_payload
        selected_id = previous['advisor']['candidate_ids'][0]
    # Exact original two-goal proposal, with only the fixture's actually owned
    # first-ad identifier substituted for the captured real ad identifier.
    agent.actions.append({'reply': '', 'task_context': {
        'version': 'rental-task-context-v2', 'control': 'unchanged', 'goals': [
            {'kind': 'source_inspection', 'actor': 'current_user', 'modality': 'request',
             'quote': '哪些是广告原文已经写明的，哪些还需要问屋主？',
             'listing_ids': [selected_id], 'original_text': True},
            {'kind': 'explanation', 'actor': 'current_user', 'modality': 'request',
             'quote': CONDITION, 'listing_ids': [selected_id]},
        ]}})
    mid = uuid4().hex
    response = post(agent, ORIGINAL, revision=previous['preference_state']['revision'], message_id=mid)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['conversation_agent']['final_answer_valid'], result
    assert not result['conversation_agent']['errors'], result
    assert result['advisor']['candidate_ids'] == [selected_id]
    # A committed turn advances the optimistic revision even without a need
    # write. The saved content, not the prior concurrency token, is unchanged.
    assert result['preference_state']['revision'] == previous['preference_state']['revision'] + 1
    assert {k: v for k, v in result['preference_state'].items() if k != 'revision'} == {
        k: v for k, v in previous['preference_state'].items() if k != 'revision'}
    assert '1200' in result['reply'] and 'No smoking' in result['reply']
    with agent.factory() as session:
        rows = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == result['workflow_run_id'])))
        assert [r.tool_name for r in rows] == ['listings.detail']
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.search_paused is False
        saved = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.workflow_run_id == result['workflow_run_id']))
        assert saved.user_message == ORIGINAL and saved.assistant_reply == result['reply']
        assert saved.response_payload['conversation_agent']['notes'] == previous['conversation_agent']['notes']
    counts = len(agent.calls), [e.id for e in events_for(agent, result)]
    replay = post(agent, ORIGINAL, revision=previous['preference_state']['revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == result['reply']
    assert counts == (len(agent.calls), [e.id for e in events_for(agent, result)])

"""Controlled original P shapes through HTTP/PG; not a new live first trial."""
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_original_P_literal_boundaries import HELPER, SOURCE
from test_rental_task_lifecycle_v2_postgres import (
    install_inventory_io,
    qualified_runtime,
)
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_note_model_readview_postgres import (
    test_complete_original_followup_keeps_notes_and_cold_source_scope_without_new_discovery as prior_source,
)

from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun
from api.services.conversation_context import load_conversation_context


@pytest.mark.parametrize('native', [False, True])
def test_original_first_source_question_delivers_one_owned_read_cold_and_replay(agent, monkeypatch, native):  # noqa: F811
    prior_source(agent, monkeypatch)
    qualified_runtime(agent, monkeypatch, native=native)
    with agent.factory() as session:
        prior = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.task_id == agent.task).order_by(RentalPreferenceTurn.sequence.desc()))
        previous = prior.response_payload
        selected = previous['advisor']['candidate_ids'][0]
    agent.actions.append({'reply': '', 'task_context': {'version': 'rental-task-context-v2',
        'goals': [{'kind': 'source_inspection', 'actor': 'current_user', 'modality': 'request',
            'quote': SOURCE, 'listing_ids': [selected], 'original_text': True}]}})
    before = len(agent.calls)
    mid = uuid4().hex
    response = post(agent, SOURCE, revision=previous['preference_state']['revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'] and not body['conversation_agent']['errors'], body
    assert len(agent.calls) == before + 1
    assert body['advisor']['candidate_ids'] == [selected]
    assert '1200' in body['reply'] and ('房' in body['reply'] or 'room' in body['reply'])
    with agent.factory() as session:
        tools = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [tool.tool_name for tool in tools] == ['listings.detail']
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
    replay = post(agent, SOURCE, revision=previous['preference_state']['revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == before + 1


@pytest.mark.parametrize('native', [False, True])
def test_original_helper_all_eleven_conditions_save_without_repeat_budget_question(agent, monkeypatch, native):  # noqa: F811
    qualified_runtime(agent, monkeypatch, native=native)
    _, calls, measured = install_inventory_io(agent, monkeypatch)
    agent.actions.append({'reply': '', 'task_context': {'version': 'rental-task-context-v2',
        'goals': [{'kind': 'personal_comparison', 'actor': 'current_user', 'modality': 'request',
            'quote': '请按爸爸的条件实际查房，比较广告报价和规定'}]}, 'changes': {
        'pets': '没有宠物', 'occupants': 1, 'workplace': 'Toa Payoh MRT 附近',
        'lease_term': '一年', 'rental_mode': 'shared', 'room_privacy': 'private_room',
        'visitors_policy': 'not_required', 'cooking_required': False,
        'budget_ceiling_sgd': 1950, 'private_bathroom_required': False,
        'landlord_cohabitation_accepted': True,
        'evidence_clauses': {'pets': 12, 'occupants': 3, 'workplace': 6, 'lease_term': 10,
            'rental_mode': 7, 'room_privacy': 7, 'visitors_policy': 13, 'cooking_required': 14,
            'budget_ceiling_sgd': 8, 'private_bathroom_required': 15,
            'landlord_cohabitation_accepted': 16},
        'context_clause_indices': [0, 1, 2, 4, 5, 9, 11]}})
    mid = uuid4().hex
    response = post(agent, HELPER, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    # The original expressly defers routes: retain the restrictive diagnostic,
    # rather than treating this successful no-route boundary as an error-free turn.
    assert body['conversation_agent']['errors'] == ['ROUTE.WORK_DEFERRED'], body
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    assert values['household.occupants'] == 1 and values['budget.max_monthly_sgd'] == 1950
    assert len(values) == 11 and values['household.pets'] == 'none'
    assert values['cooking.required'] is False and values['private_bathroom.required'] is False
    assert values['landlord_resident.accepted'] is True and values['policy.visitors'] == 'not_required'
    assert values['destination.workplace'] == 'Toa Payoh MRT 附近'
    assert 'listings.search' in calls and not measured
    assert '你每月租金预算大概多少' not in body['reply']
    with agent.factory() as session:
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
    before = len(agent.calls), len(calls)
    replay = post(agent, HELPER, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['preference_state'] == body['preference_state']
    assert before == (len(agent.calls), len(calls))

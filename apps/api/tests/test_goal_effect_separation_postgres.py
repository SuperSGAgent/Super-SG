"""Actual HTTP/persistence with deterministic model I/O; no live-provider claim."""
import json
from copy import deepcopy
from pathlib import Path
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

from api.persistence.models import (
    RentalPreferenceTurn,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
)
from api.services import conversation_commutes, dynamic_places
from api.services.conversation_context import load_conversation_context
from api.services.conversation_tools import ConversationTools
from api.services.rental_task_lifecycle import restore_checkpoint

ORIGINAL = json.loads((Path(__file__).parent / 'fixtures' /
    'original_C41_F2_control_intake_failure.json').read_text())['turns'][0]


@pytest.mark.parametrize('native', [False, True])
@pytest.mark.parametrize('first_goal', ['personal_comparison', 'needs'])
def test_paused_discovery_retains_actual_intake_and_question_without_model_repair(agent, monkeypatch, native, first_goal):  # noqa: F811
    if native:
        qualified_runtime(agent, monkeypatch, native=True)
    else:
        actual_responses(agent, monkeypatch)
    value = deepcopy(ORIGINAL['proposals'][0]['proposal'])
    value['task_context']['goals'][0]['kind'] = first_goal
    agent.actions.append(value)
    mid = uuid4().hex
    with agent.factory() as session:
        entry_context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
    response = post(agent, ORIGINAL['message'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    assert value['reply'] in body['reply'], body['reply']
    assert len(agent.calls) == 1, body
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    assert values['budget.max_monthly_sgd'] == 2200
    assert values['household.occupants'] == 1
    assert values['destination.school'] == 'Canadian International School'
    proof = next(e.payload for e in events_for(agent, body) if e.event_type == 'agent.task_completion')
    if first_goal == 'personal_comparison':
        assert proof['status'] == 'partial'  # Suspended query, never completed.
        assert proof['goals'][0]['status'] == 'partial'
        assert 'execution_suspended' in proof['goals'][0]['missing']
    else:
        assert proof['goals'][0]['status'] == 'delivered'
    assert proof['goals'][1]['status'] == 'delivered'
    with agent.factory() as session:
        calls = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [c.tool_name for c in calls] == ['preferences.propose']
        saved = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
        assert saved.assistant_reply == body['reply']
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.search_paused
        assert len(cold.pending_goal_refs) == (1 if first_goal == 'personal_comparison' else 0)
        if cold.pending_goal_refs:
            assert cold.pending_goal_refs[0].activation is None
            assert cold.pending_goal_refs[0].goal_id == proof['goals'][0]['goal_id']
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
        fresh = ConversationTools(entry_context, message=ORIGINAL['message'], message_id=mid,
            user_id=USER_ID, task_id=agent.task, task_protocol='rental-task-context-v2', allow_commute=True)
        run = session.get(RentalWorkflowRun, body['workflow_run_id'])
        assert restore_checkpoint(session, None, run, fresh)
        assert fresh.task_state.search_paused
        assert fresh.task_state.purpose.goals[0].kind == first_goal
        assert [g.model_dump(mode='json') for g in fresh.task_state.completion] == proof['goals']
    replay = post(agent, ORIGINAL['message'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == 1


@pytest.mark.parametrize('native', [False, True])
def test_complete_control_and_request_use_same_policy_for_one_resumed_pipeline(agent, monkeypatch, native):  # noqa: F811
    if native:
        qualified_runtime(agent, monkeypatch, native=True)
    else:
        actual_responses(agent, monkeypatch)
    rows, calls, measured = install_inventory_io(agent, monkeypatch)
    from test_dynamic_places import point
    monkeypatch.setattr(dynamic_places.OwnedPlaceLookup, 'resolve', lambda self, query:
        point('CANADIAN INTERNATIONAL SCHOOL LAKESIDE').model_copy(update={'query_text': query}))
    measure = conversation_commutes.check_candidate_commute

    def campus_measure(*args, **kwargs):
        result = measure(*args, **kwargs)
        result['destination_reference'] = {'label': 'Canadian International School Lakeside',
            'address': '7 Jurong West Street 41'}
        return result

    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', campus_measure)
    agent.actions.append(deepcopy(ORIGINAL['proposals'][0]['proposal']))
    first = post(agent, ORIGINAL['message']).json()
    turn = json.loads((Path(__file__).parent / 'fixtures' /
        'original_C41_F2_control_intake_failure.json').read_text())['turns'][1]
    agent.actions.append(deepcopy(turn['proposals'][0]['proposal']))
    count = len(calls)
    mid = uuid4().hex
    with agent.factory() as session:
        entry_context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
    response = post(agent, turn['message'], revision=first['preference_state']['revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    assert len(agent.calls) == 2, body
    assert calls[count:] == ['preferences.propose', 'places.lookup', 'listings.search', 'commute.compare']
    assert set(measured) == {row.listing_id for row in rows}
    assert body['advisor']['candidate_ids']
    with agent.factory() as session:
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert not cold.search_paused
        fresh = ConversationTools(entry_context, message=turn['message'], message_id=mid,
            user_id=USER_ID, task_id=agent.task, task_protocol='rental-task-context-v2', allow_commute=True)
        run = session.get(RentalWorkflowRun, body['workflow_run_id'])
        assert restore_checkpoint(session, None, run, fresh)
        assert not fresh.task_state.search_paused
        assert fresh.task_state.purpose.control_quote == turn['proposals'][0]['proposal']['task_context']['control_quote']
    replay = post(agent, turn['message'], revision=first['preference_state']['revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == 2
    assert len(calls) == count + 4


@pytest.mark.parametrize('native', [False, True])
def test_saved_needs_paused_objective_and_numeric_explanation_deliver_independently(agent, monkeypatch, native):  # noqa: F811
    from test_task_purpose_v2_binding import proposal
    if native:
        qualified_runtime(agent, monkeypatch, native=True)
    else:
        actual_responses(agent, monkeypatch)
    message = '请帮我找房。一个人住，预算最多1600。请暂停找房。请解释押一付一是什么意思。'
    context = proposal('请帮我找房', 'personal_comparison')
    context['goals'] += proposal('一个人住，预算最多1600', 'needs')['goals']
    context['goals'] += proposal('请解释押一付一是什么意思', 'factual')['goals']
    context.update(control='pause', control_quote='请暂停找房')
    reply = '押一付一通常指一个月押金和一个月预付租金。例如月租700新元，起租时这两项合计1400新元；其他费用以合同为准。'
    agent.actions.append({'task_context': context,
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1600}, 'reply': reply})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'] and reply in body['reply'], body
    assert len(agent.calls) == 1
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    assert values['budget.max_monthly_sgd'] == 1600 and values['household.occupants'] == 1
    proof = next(e.payload for e in events_for(agent, body) if e.event_type == 'agent.task_completion')
    assert [g['status'] for g in proof['goals']] == ['partial', 'delivered', 'delivered']
    with agent.factory() as session:
        calls = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [c.tool_name for c in calls] == ['preferences.propose']
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.search_paused and len(cold.pending_goal_refs) == 1
        saved = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
        assert saved.assistant_reply == body['reply']
    replay = post(agent, message, message_id=mid)
    assert replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    assert len(agent.calls) == 1

"""Original USED sequences with controlled I/O, cold state and replay."""
import json
from copy import deepcopy
from decimal import Decimal
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_original_C34_delivery_boundaries import original_case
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

from api.domain.rental_decision import decision_evidence
from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun
from api.services import conversation_commutes, conversation_tools, dynamic_places
from api.services.conversation_context import load_conversation_context
from api.services.search import _projection_metadata


def runtime(agent, monkeypatch, native):  # noqa: F811
    if native:
        qualified_runtime(agent, monkeypatch, native=True)
    else:
        actual_responses(agent, monkeypatch)


def submit(agent, turn, previous=None, target=None, proposals=None, mid=None):  # noqa: F811
    for entry in proposals or turn['proposals']:
        value = deepcopy(entry['proposal'])
        if target:
            for goal in value.get('task_context', {}).get('goals', []):
                if goal.get('listing_ids'):
                    goal['listing_ids'] = [target]  # Correct original FIRST, not a wrong-ID repair.
        agent.actions.append(value)
    response = post(agent, turn['message'], message_id=mid or uuid4().hex,
        revision=previous['preference_state']['revision'] if previous else 0)
    assert response.status_code == 200, response.text
    return response.json()


def cold_and_replay(agent, turn, before, body, mid, counts):  # noqa: F811
    with agent.factory() as session:
        saved = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
        assert saved.user_message == turn['message'] and saved.assistant_reply == body['reply']
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
    models, calls = counts
    replay = post(agent, turn['message'], revision=before['preference_state']['revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == models
    return cold, calls


@pytest.mark.parametrize('native', [False, True])
@pytest.mark.parametrize('unsupported_first', [False, True])
def test_literal_campus_address_direct_or_genuinely_bad_entity_correction_uses_one_writer(agent, monkeypatch, native, unsupported_first):  # noqa: F811
    runtime(agent, monkeypatch, native)
    rows, calls, measured = install_inventory_io(agent, monkeypatch)
    # The controlled reference must name the requested campus, not borrow NUS.
    from test_dynamic_places import point
    monkeypatch.setattr(dynamic_places.OwnedPlaceLookup, 'resolve', lambda self, query:
        point('CANADIAN INTERNATIONAL SCHOOL LAKESIDE').model_copy(update={'query_text': query}))
    original_measure = conversation_commutes.check_candidate_commute
    def measure(*args, **kwargs):
        value = original_measure(*args, **kwargs)
        value['destination_reference'] = {'label': 'Canadian International School Lakeside'}
        return value
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', measure)
    initial, followup = original_case('F2')
    followup = deepcopy(followup)
    if unsupported_first:
        followup['proposals'][0]['proposal']['changes']['school'] = '7 Jurong West Street 42，邮编649414'
    first = submit(agent, initial)
    assert first['conversation_agent']['final_answer_valid'] and not measured
    before = len(calls), len(agent.calls)
    mid = uuid4().hex
    body = submit(agent, followup, first, proposals=followup['proposals'], mid=mid)
    assert body['conversation_agent']['final_answer_valid'], body
    assert calls[before[0]:] == ['preferences.propose', 'places.lookup', 'listings.search', 'commute.compare'], body
    assert len(agent.calls) == before[1] + (2 if unsupported_first else 1) and body['conversation_agent']['tool_calls'] == 4
    assert set(measured) == {row.listing_id for row in rows}
    assert body['advisor']['candidate_ids'] and 'TASK.TOOL_BUDGET_EXHAUSTED' not in body['conversation_agent']['errors']
    values = {value['field']: value['value'] for value in body['preference_state']['values']}
    assert values['destination.school'] == ('Canadian International School Lakeside 校区'
        if unsupported_first else '7 Jurong West Street 41，邮编649414')
    assert values['budget.max_monthly_sgd'] == 2200 and values['household.occupants'] == 1
    with agent.factory() as session:
        writes = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'],
            RentalWorkflowToolRun.tool_name == 'preferences.propose')))
        assert len(writes) == 1
        assert writes[0].parameters['patch']['operations']
    cold, _ = cold_and_replay(agent, followup, first, body, mid, (len(agent.calls), len(calls)))
    assert any(note.quote == '我确认是 Lakeside 校区' for note in cold.notes)
    assert len(calls) == before[0] + 4


def sources(agent, monkeypatch, party):  # noqa: F811
    seed, calls, measured = install_inventory_io(agent, monkeypatch)
    rows = []
    for number in range(3):
        key = uuid4()
        quote = '普通房，单人900/月。' if party == 1 else '普通房，两个人住1200一个月。'
        rows.append(seed[0].model_copy(update={'listing_id': key, 'observation_id': uuid4(),
            'title': f'Controlled {number + 1} House', 'address': f'Controlled {number + 1} House',
            'description': quote, 'monthly_rent_sgd': Decimal(900 if party == 1 else 1200),
            'diversity_group': str(key)}))
    def source_inventory(session, request, **kwargs):
        projection = _projection_metadata(session)
        context = kwargs['assessment_context']
        ids = kwargs.get('only_listing_ids')
        selected = [row for row in rows if ids is None or row.listing_id in ids]
        current = tuple(row.model_copy(update={'candidate_assessment': decision_evidence(row,
            context.state, reports=context.reports, owner_id=context.owner_id, task_id=context.task_id,
            context_epoch=context.context_epoch, catalog_revision=projection.catalog_revision)}) for row in selected)
        return inventory(*current).model_copy(update={'projection': projection})
    monkeypatch.setattr(conversation_tools, 'search_listings', source_inventory)
    return calls, measured


@pytest.mark.parametrize('native', [False, True])
def test_original_saved_ceiling_acknowledgement_survives_finalizer_cold_and_replay(agent, monkeypatch, native):  # noqa: F811
    runtime(agent, monkeypatch, native)
    calls, measured = sources(agent, monkeypatch, 1)
    initial, source, edit = original_case('O1')
    first = submit(agent, initial)
    target = first['advisor']['candidate_ids'][0]
    second = submit(agent, source, first, target=target)
    before = len(calls), len(agent.calls)
    mid = uuid4().hex
    body = submit(agent, edit, second, mid=mid)
    assert body['conversation_agent']['final_answer_valid'], body
    assert calls[before[0]:] == ['preferences.propose'] and len(agent.calls) == before[1] + 1
    assert '1450' in body['reply'] and '暂停' in body['reply'] and not measured
    assert '尚未形成可用结果' not in body['reply'] and 'MONTHLY_PRICE' not in str(body['conversation_agent']['errors'])
    assert {value['field']: value['value'] for value in body['preference_state']['values']}['budget.max_monthly_sgd'] == 1450
    cold, _ = cold_and_replay(agent, edit, second, body, mid, (len(agent.calls), len(calls)))
    assert cold.search_paused and len(calls) == before[0] + 1


@pytest.mark.parametrize('native', [False, True])
def test_original_turn_only_bad_pause_corrects_to_unchanged_then_reads_first(agent, monkeypatch, native):  # noqa: F811
    runtime(agent, monkeypatch, native)
    calls, measured = sources(agent, monkeypatch, 2)
    turns = original_case('O2')
    previous = None
    for turn in turns[:3]:
        previous = submit(agent, turn, previous)
        assert previous['conversation_agent']['final_answer_valid'], previous
    target = previous['advisor']['candidate_ids'][0]
    before = len(calls), len(agent.calls)
    mid = uuid4().hex
    body = submit(agent, turns[3], previous, target=target, proposals=turns[3]['proposals'][:2], mid=mid)
    assert body['conversation_agent']['final_answer_valid'], body
    assert len(agent.calls) == before[1] + 2 and calls[before[0]:] == ['listings.detail']
    assert body['advisor']['candidate_ids'] == [target] and '1200' in body['reply']
    assert body['preference_state']['values'] == previous['preference_state']['values'] and not measured
    assert body['conversation_agent']['errors'] == ['LLM.MALFORMED_RESPONSE']  # Correct first control rejection retained.
    proof = next(event.payload for event in events_for(agent, body) if event.event_type == 'agent.task_completion')
    assert proof['status'] == 'delivered' and not proof['pending_goal_obligations'], json.dumps(proof)
    assert len(proof['goals']) == 4 and all(goal['status'] == 'delivered' for goal in proof['goals'])
    cold, _ = cold_and_replay(agent, turns[3], previous, body, mid, (len(agent.calls), len(calls)))
    assert not cold.search_paused and len(calls) == before[0] + 1  # No durable STOP minted by the turn-local ban.

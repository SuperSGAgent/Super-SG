"""Original three-turn, multi-source sequence; no preparatory detail read."""
import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_original_compositional_need_grammar_postgres import (
    actual_responses,
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_rental_task_lifecycle_v2_postgres import (
    install_inventory_io,
    qualified_runtime,
)
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.domain.rental_decision import decision_evidence
from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun
from api.services import conversation_tools
from api.services.conversation_context import load_conversation_context
from api.services.search import _projection_metadata

FIXTURE = json.loads((Path(__file__).parent / 'fixtures/original_C33_P_source_gap.json').read_text())


@pytest.mark.parametrize('case', FIXTURE['cases'], ids=lambda case: case['id'])
@pytest.mark.parametrize('native', [False, True])
def test_original_three_turn_source_gap_keeps_order_scope_cold_and_replay(agent, monkeypatch, case, native):  # noqa: F811
    if native:
        qualified_runtime(agent, monkeypatch, native=True)
    else:
        actual_responses(agent, monkeypatch)
    seed, calls, measured = install_inventory_io(agent, monkeypatch)
    rows = tuple(seed[0].model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(),
        'title': f'Controlled {n} House', 'address': f'Controlled {n} House'}) for n in range(1, 4))

    def source_inventory(session, request, **kwargs):
        projection = _projection_metadata(session)
        context = kwargs['assessment_context']
        ids = kwargs.get('only_listing_ids')
        found = tuple(row for row in rows if ids is None or row.listing_id in ids)
        current = tuple(row.model_copy(update={'candidate_assessment': decision_evidence(
            row, context.state, reports=context.reports, owner_id=context.owner_id,
            task_id=context.task_id, context_epoch=context.context_epoch,
            catalog_revision=projection.catalog_revision)}) for row in found)
        return inventory(*current).model_copy(update={'projection': projection})

    monkeypatch.setattr(conversation_tools, 'search_listings', source_inventory)
    initial, interruption, followup = case['turns']
    agent.actions.append(deepcopy(initial['proposal']))
    response = post(agent, initial['message'], message_id=uuid4().hex)
    assert response.status_code == 200, response.text
    first = response.json()
    assert first['conversation_agent']['final_answer_valid'], first
    assert 'listings.search' in calls and 'listings.detail' not in calls
    assert first['recommendation'] is not None
    selected = first['advisor']['candidate_ids']
    assert len(selected) >= 2 and not measured
    with agent.factory() as session:
        cold_before = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        original_refs = cold_before.historical_candidate_refs
        assert len(original_refs) == 3
        assert [ref['listing_id'] for ref in original_refs][:2] == selected[:2]
        assert {ref['display_sequence'] for ref in original_refs} == {'1'}
    before_tools = len(calls)
    agent.actions.append(deepcopy(interruption['proposal']))
    response = post(agent, interruption['message'], revision=first['preference_state']['revision'], message_id=uuid4().hex)
    assert response.status_code == 200, response.text
    middle = response.json()
    assert middle['conversation_agent']['final_answer_valid'], middle
    assert middle['recommendation'] is None
    assert calls[before_tools:] == ([] if case['id'] == 'P1' else ['preferences.propose'])
    with agent.factory() as session:
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert [r['listing_id'] for r in cold.historical_candidate_refs] == [r['listing_id'] for r in original_refs]
        assert {r['display_sequence'] for r in cold.historical_candidate_refs} == {'1'}
        assert {r['latest_turn_sequence'] for r in cold.historical_candidate_refs} == {'2'}
        assert cold.search_paused is (case['id'] == 'P2')
    target = selected[case['source_ordinal']]
    output = deepcopy(followup['proposal'])
    # Controlled equivalent of the original CORRECT selected ID, not a repair
    # of any wrong model ID or replacement of an original first execution.
    for goal in output['task_context']['goals']:
        goal['listing_ids'] = [target]
    agent.actions.extend(deepcopy(output) for _ in range(4))
    before_models, before_tools = len(agent.calls), len(calls)
    mid = uuid4().hex
    revision = middle['preference_state']['revision']
    response = post(agent, followup['message'], revision=revision, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    assert not any('SOURCE_SCOPE_NOT_BOUND' in error for error in body['conversation_agent']['errors']), body
    assert len(agent.calls) == before_models + 1
    assert calls[before_tools:] == ['listings.detail']
    assert body['advisor']['candidate_ids'] == [target]
    assert '900' in body['reply'] and '房' in body['reply']
    assert body['preference_state']['values'] == middle['preference_state']['values']
    with agent.factory() as session:
        saved = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
        assert saved.user_message == followup['message'] and saved.assistant_reply == body['reply']
        assert saved.sequence == 3
        tools = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [tool.tool_name for tool in tools] == ['listings.detail']
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
        assert cold.search_paused is (case['id'] == 'P2')
    before = len(agent.calls), len(calls)
    replay = post(agent, followup['message'], revision=revision, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and before == (len(agent.calls), len(calls))

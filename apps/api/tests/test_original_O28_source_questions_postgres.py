"""Original source questions bind actual disclosed IDs and preserve cold state."""
from copy import deepcopy
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_original_O28_repair_contract import original
from test_owned_universal_choice_projection_postgres import (
    test_complete_original_with_signed_quantifier_canonical_smoking_cold_replay as initial_turn,
)
from test_rental_task_lifecycle_v2_postgres import events_for, qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun
from api.services import conversation_tools
from api.services.conversation_context import load_conversation_context


@pytest.mark.parametrize('native', [False, True])
@pytest.mark.parametrize('source_case,index,proposal_index', [('O1', 1, 1), ('O2', 3, 0)])
def test_original_source_question_http_direct_known_unknown_and_inert_replay(
        agent, monkeypatch, native, source_case, index, proposal_index):  # noqa: F811
    initial_turn(agent, monkeypatch, '我们都不吸烟', 'pass')
    with agent.factory() as session:
        turn = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task))
        first = deepcopy(turn.response_payload)
        was_paused = load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
    first_id = first['advisor']['candidate_ids'][0]
    reads = []
    search = conversation_tools.search_listings
    def owned_only(session, request, **kwargs):
        subset = kwargs.get('only_listing_ids')
        assert tuple(map(str, subset or ())) == (first_id,), 'Only the owned first advertisement may be read'
        reads.extend(map(str, subset))
        result = search(session, request, **kwargs)
        rows = tuple(row for row in result.listings if row.listing_id in subset)
        return result.model_copy(update={'listings': rows, 'total': len(rows)})
    monkeypatch.setattr(conversation_tools, 'search_listings', owned_only)
    if native:
        qualified_runtime(agent, monkeypatch, native=True)
    record = original(source_case, index)
    value = deepcopy(record['proposals'][proposal_index])
    value['task_context']['goals'][0]['listing_ids'] = [first_id]
    agent.actions.append(value)
    before = len(agent.calls)
    mid = uuid4().hex
    response = post(agent, record['message'], revision=first['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    assert len(agent.calls) == before + 1 and reads == [first_id], body
    assert body['advisor']['candidate_ids'] == [first_id]
    assert '房间与人数：' in body['reply'] and '人数上限' in body['reply']
    if source_case == 'O2':
        assert '计价依据：' in body['reply'] and '1200' in body['reply']
        assert '两人' in body['reply'] and ('确认' in body['reply'] or '询问' in body['reply'])
    with agent.factory() as session:
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.search_paused is was_paused
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
        assert body['preference_state']['values'] == first['preference_state']['values']
        tools = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [row.tool_name for row in tools] == ['listings.detail']
    event_ids = [event.id for event in events_for(agent, body)]
    counts = len(agent.calls), tuple(reads)
    replay = post(agent, record['message'], revision=first['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply']
    assert replay.json()['preference_state'] == body['preference_state']
    assert counts == (len(agent.calls), tuple(reads))
    assert event_ids == [event.id for event in events_for(agent, body)]

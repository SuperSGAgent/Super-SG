"""Actual Responses original clipped selector shape, SQL cold scope and replay."""
from copy import deepcopy
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_original_source_selector_frame import MESSAGE, QUOTE
from test_owned_universal_choice_projection_postgres import (
    test_complete_original_with_signed_quantifier_canonical_smoking_cold_replay as initial_turn,
)
from test_rental_task_lifecycle_v2_postgres import events_for
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun
from api.routes import rental_chat
from api.services import conversation_tools
from api.services.conversation_context import load_conversation_context


@pytest.mark.parametrize('wrong', [False, True])
def test_actual_clipped_price_question_keeps_original_first_only_source_bound_cold_replay(agent, monkeypatch, wrong):  # noqa: F811
    initial_turn(agent, monkeypatch, '我们都不吸烟', 'pass')
    with agent.factory() as session:
        prior = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task))
        prior_payload = deepcopy(prior.response_payload)
        ids = prior_payload['advisor']['candidate_ids']
        assert len(ids) == 2
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert [r['listing_id'] for r in cold.historical_candidate_refs] == ids
    original_search = conversation_tools.search_listings
    reads = []
    def read_only(session, request, **kwargs):
        subset = kwargs.get('only_listing_ids')
        assert subset is not None, 'No new discovery for this current original request'
        reads.extend(map(str, subset))
        assert tuple(map(str, subset)) == (ids[0],), 'No second displayed source may be read'
        result = original_search(session, request, **kwargs)
        rows = tuple(r for r in result.listings if r.listing_id in subset)
        return result.model_copy(update={'listings': rows, 'total': len(rows)})
    monkeypatch.setattr(conversation_tools, 'search_listings', read_only)
    # Keep original actual C16 quote/kind/original_text shape; substitute only
    # the controlled fixture's corresponding owned ID, never use model-ID trust.
    action = {'reply': '只核查上一条第一套广告原文，不重新搜索或讨论其他房源。',
        'task_context': proposal(QUOTE, 'source_inspection',
            listing_ids=[ids[int(wrong)]], original_text=True)}
    agent.actions.extend([action] * (8 if wrong else 1))
    runtime = rental_chat.AgentRuntime
    submitted = []
    class Capture:
        def __init__(self, release): self.delegate = runtime(release)
        def generate_structured(self, **kwargs):
            submitted.append(deepcopy(kwargs['messages']))
            return self.delegate.generate_structured(**kwargs)
    monkeypatch.setattr(rental_chat, 'AgentRuntime', Capture)
    mid = uuid4().hex
    response = post(agent, MESSAGE, revision=prior_payload['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert submitted[0][-1] == {'role': 'user', 'content': MESSAGE}
    events = events_for(agent, body)
    visible = next(e.payload['visible_arguments'] for e in events if e.event_type == 'agent.task_visible_proposal')
    assert visible['task_context']['goals'][0]['quote'] == QUOTE
    assert visible['task_context']['goals'][0]['listing_ids'] == [ids[int(wrong)]]
    with agent.factory() as session:
        tool_rows = list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert session.get(RentalPreferenceTurn, prior.id).response_payload == prior_payload
        if wrong:
            assert not tool_rows and not reads
            assert 'TASK.SOURCE_SCOPE_NOT_BOUND' in body['conversation_agent']['errors']
        else:
            assert body['conversation_agent']['final_answer_valid'], body
            assert reads == [ids[0]]
            assert [t.tool_name for t in tool_rows] == ['listings.detail']
            assert tool_rows[0].parameters['listing_id'] == ids[0]
            assert body['advisor']['candidate_ids'] == [ids[0]]
            assert len(body['recommendation']['preview']) == 1
            final = [e.payload['state'] for e in events if e.event_type == 'agent.rental_task_checkpoint'][-1]
            assert final['purpose']['goals'][0]['listing_ids'] == [ids[0]]
            assert final['purpose']['goals'][0]['quote'] == QUOTE
            cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
            assert [r['listing_id'] for r in cold.historical_candidate_refs if r['display_sequence'] == '2'] == [ids[0]]
            assert cold.preferences.model_dump(mode='json') == body['preference_state']
    counts = len(agent.calls), list(reads), [e.id for e in events]
    replay = post(agent, MESSAGE, revision=prior_payload['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply']
    assert counts == (len(agent.calls), reads, [e.id for e in events_for(agent, body)])

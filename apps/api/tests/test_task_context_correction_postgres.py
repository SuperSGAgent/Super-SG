"""Original restrictive source question -> bounded correction -> one owned read."""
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


@pytest.mark.parametrize('wrong_id', [False, True])
def test_restrictive_control_correction_keeps_original_first_only_and_replay(agent, monkeypatch, wrong_id):  # noqa: F811
    initial_turn(agent, monkeypatch, '我们都不吸烟', 'pass')
    with agent.factory() as session:
        prior = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task))
        before = deepcopy(prior.response_payload)
        ids = before['advisor']['candidate_ids']
        assert len(ids) == 2
    raw = proposal(QUOTE, 'source_inspection', listing_ids=[ids[0]], original_text=True)
    raw.update(control='pause', control_quote='也不要重新搜索')
    fixed = proposal(QUOTE, 'source_inspection', listing_ids=[ids[int(wrong_id)]], original_text=True)
    agent.actions.extend([{'task_context': raw}, *([{'task_context': fixed}] * (7 if wrong_id else 1))])
    search = conversation_tools.search_listings
    reads = []
    def owned_only(session, request, **kwargs):
        subset = kwargs.get('only_listing_ids')
        assert subset and tuple(map(str, subset)) == (ids[0],)
        reads.extend(map(str, subset))
        result = search(session, request, **kwargs)
        rows = tuple(r for r in result.listings if r.listing_id in subset)
        return result.model_copy(update={'listings': rows, 'total': len(rows)})
    monkeypatch.setattr(conversation_tools, 'search_listings', owned_only)
    runtime = rental_chat.AgentRuntime
    packets = []
    class Capture:
        def __init__(self, release): self.delegate = runtime(release)
        def generate_structured(self, **kwargs):
            packets.append(deepcopy(kwargs))
            if len(packets) > 1:
                assert set(kwargs['response_model'].model_fields) == {'task_context'}
                with agent.factory() as session:
                    assert not list(session.scalars(select(RentalWorkflowToolRun).where(
                        RentalWorkflowToolRun.task_id == agent.task,
                        RentalWorkflowToolRun.created_at > prior.created_at)))
            return self.delegate.generate_structured(**kwargs)
    monkeypatch.setattr(rental_chat, 'AgentRuntime', Capture)
    mid = uuid4().hex
    response = post(agent, MESSAGE, revision=before['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(packets) >= 2
    # A consultation turn has its own revision/metadata; accepted intent is
    # unchanged. Keep the first overstrict whole-state observer failure.
    assert body['preference_state']['revision'] == before['preference_state']['revision'] + 1
    for key in before['preference_state'].keys() - {'revision', 'consultation'}:
        assert body['preference_state'][key] == before['preference_state'][key]
    with agent.factory() as session:
        rows = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert session.get(RentalPreferenceTurn, prior.id).response_payload == before
        if wrong_id:
            assert not rows and not reads
            assert not body['conversation_agent']['final_answer_valid']
        else:
            assert body['conversation_agent']['model_calls'] == 2
            assert body['conversation_agent']['final_answer_valid'], body
            assert reads == [ids[0]]
            assert [r.tool_name for r in rows] == ['listings.detail']
            assert body['advisor']['candidate_ids'] == [ids[0]]
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
    events = [e.id for e in events_for(agent, body)]
    counts = len(agent.calls), list(reads)
    replay = post(agent, MESSAGE, revision=before['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply']
    assert counts == (len(agent.calls), reads)
    assert events == [e.id for e in events_for(agent, body)]

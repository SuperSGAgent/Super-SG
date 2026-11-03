"""Original fees rejection recovers only its quote through HTTP/SQL, never scope."""
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_original_source_selector_frame import MESSAGE as FIRST_MESSAGE
from test_original_source_selector_frame import QUOTE
from test_owned_universal_choice_projection_postgres import (
    test_complete_original_with_signed_quantifier_canonical_smoking_cold_replay as initial_turn,
)
from test_rental_task_lifecycle_v2_postgres import events_for, qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_source_quote_context_review import FIXED, MESSAGE, ORIGINAL
from test_task_purpose_v2_binding import proposal

from api.llm.contracts import GenerationUsage
from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun
from api.routes import rental_chat
from api.services import conversation_tools
from api.services.conversation_context import load_conversation_context


@pytest.mark.parametrize('native', [False, True])
@pytest.mark.parametrize('blocked', [False, True])
def test_original_fee_quote_review_owned_detail_cold_and_inert_replay(agent, monkeypatch, native, blocked):  # noqa: F811
    initial_turn(agent, monkeypatch, '我们都不吸烟', 'pass')
    with agent.factory() as session:
        prior = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task))
        initial = deepcopy(prior.response_payload)
    first_id = initial['advisor']['candidate_ids'][0]
    reads = []
    original_search = conversation_tools.search_listings
    def owned_only(session, request, **kwargs):
        subset = kwargs.get('only_listing_ids')
        assert tuple(map(str, subset or ())) == (first_id,)
        reads.extend(map(str, subset))
        result = original_search(session, request, **kwargs)
        rows = tuple(row for row in result.listings if row.listing_id in subset)
        return result.model_copy(update={'listings': rows, 'total': len(rows)})
    monkeypatch.setattr(conversation_tools, 'search_listings', owned_only)
    agent.actions.append({'task_context': proposal(QUOTE, 'source_inspection', listing_ids=[first_id], original_text=True)})
    first = post(agent, FIRST_MESSAGE, revision=initial['preference_revision']).json()
    assert first['conversation_agent']['final_answer_valid'], first
    assert first['advisor']['candidate_ids'] == [first_id] and reads == [first_id]
    before_calls = len(agent.calls)
    if native:
        qualified_runtime(agent, monkeypatch, native=True)
    runtime = rental_chat.AgentRuntime
    packets = []
    class Capture:
        def __init__(self, release): self.delegate = runtime(release)
        def invoke(self, method, kwargs):
            packets.append(deepcopy(kwargs))
            if len(packets) > 1:
                if not native:
                    assert set(kwargs['response_model'].model_fields) == {'task_context'}
                assert reads == [first_id]  # No business execution before correction.
            result = getattr(self.delegate, method)(**kwargs)
            if len(packets) == 1:
                generation = replace(result.generation, usage=GenerationUsage(
                    input_tokens=35000 if blocked else 8996,
                    output_tokens=100 if blocked else 169,
                    total_tokens=35100 if blocked else 9165))
                from types import SimpleNamespace
                result = SimpleNamespace(generation=generation, **(
                    {'value': result.value} if hasattr(result, 'value') else {}))
            return result
        def generate_structured(self, **kwargs): return self.invoke('generate_structured', kwargs)
        def generate_tools(self, **kwargs): return self.invoke('generate_tools', kwargs)
    monkeypatch.setattr(rental_chat, 'AgentRuntime', Capture)
    fixed = deepcopy(ORIGINAL['rejected']['task_context'])
    fixed['goals'][0]['quote'] = FIXED
    agent.actions.extend([deepcopy(ORIGINAL['rejected']), {'task_context': fixed}])
    mid = uuid4().hex
    response = post(agent, MESSAGE, revision=first['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) - before_calls == len(packets) == (1 if blocked else 2)
    assert body['conversation_agent']['final_answer_valid'] is (not blocked), body
    assert reads == ([first_id] if blocked else [first_id, first_id])
    for key in first['preference_state'].keys() - {'revision', 'consultation'}:
        assert body['preference_state'][key] == first['preference_state'][key]
    with agent.factory() as session:
        rows = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [row.tool_name for row in rows] == ([] if blocked else ['listings.detail'])
        assert session.get(RentalPreferenceTurn, prior.id).response_payload == initial
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
    if not blocked:
        assert body['advisor']['candidate_ids'] == [first_id]
        assert '1200' in body['reply'] and ('未' in body['reply'] or '确认' in body['reply'])
        # The fixture's ad contains monthly rent, not fee amounts: each fee
        # must be explicitly unknown, not silently omitted or assumed free.
        assert all(label + '：' in body['reply'] for label in ['押金', '清洁费', '电费', '水费'])
        assert body['reply'].count('未明确该项金额或约定') == 4
        assert '通常待询问的项目' in body['reply'] and '不是这套房已确认的收费' in body['reply']
    events = [event.id for event in events_for(agent, body)]
    counts = len(agent.calls), tuple(reads)
    replay = post(agent, MESSAGE, revision=first['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply']
    assert counts == (len(agent.calls), tuple(reads))
    assert events == [event.id for event in events_for(agent, body)]

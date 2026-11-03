"""Original forbidden-search trace through the real HTTP workflow and tool gate."""
import json
from pathlib import Path
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_factual_answer_repair_postgres import runtime
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_rental_task_lifecycle_v2_postgres import events_for, qualified_runtime
from test_route_work_restriction_postgres import install_sources
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_composition_v2_postgres import runtime_for
from test_task_purpose_v2_binding import proposal

from api.services.conversation_context import load_conversation_context


@pytest.mark.parametrize('transport', ['json', 'native', 'responses'])
def test_original_turn_hold_is_shared_by_compiler_gate_and_cold_replay(agent, monkeypatch, transport):  # noqa: F811
    if transport == 'json':
        runtime_for(agent, monkeypatch)
    else:
        runtime(agent, monkeypatch, transport, first_input_tokens=50)
    _, searches, routes = install_sources(monkeypatch)
    case = json.loads((Path(__file__).parent / 'fixtures/original_D5_turn_discovery_hold.json').read_text())
    final = '已查到公共参考点；这不是具体公司的入口。'
    agent.actions.extend([case['proposal'], {'reply': final, 'intent': 'advise', 'citations': ['source-2']}])
    mid = uuid4().hex
    response = post(agent, case['message'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert not searches and not routes
    events = events_for(agent, body)
    assert [e.payload['tool'] for e in events if e.event_type == 'tool.authorized'] == ['preferences.propose', 'places.lookup']
    checkpoint = next(e.payload['state'] for e in reversed(events) if e.event_type == 'agent.rental_task_checkpoint')
    assert not checkpoint['search_paused']
    assert final in body['reply']
    assert body['conversation_agent']['final_answer_valid']
    completion = next(e.payload for e in events if e.event_type == 'agent.task_completion')
    assert completion['goals'][0]['status'] != 'delivered'
    assert completion['goals'][1]['status'] == 'delivered'
    with agent.factory() as session:
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
    replay = post(agent, case['message'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == 2
    # Same saved requirements are ready for discovery on the next turn. The
    # previous hold is not a durable STOP; this turn separately excludes routes.
    if transport == 'native':
        qualified_runtime(agent, monkeypatch, native=True)
    agent.actions.append({'task_context': proposal('请继续找房'), 'reply': ''})
    next_turn = post(agent, '请继续找房，不要计算路线。', revision=body['preference_revision'])
    assert next_turn.status_code == 200, next_turn.text
    assert len(searches) == 1 and not routes

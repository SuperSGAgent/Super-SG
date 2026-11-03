"""Original N sequence in isolated HTTP/PG; not a live FIRST replacement."""
import json
from pathlib import Path
from uuid import uuid4

import pytest
from test_conversation_agent_postgres import postgres_engine  # noqa: F401
from test_original_C34_delivery_postgres import (
    cold_and_replay,
    runtime,
    sources,
    submit,
)
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_rental_task_lifecycle_v2_postgres import events_for
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401


@pytest.mark.parametrize('native', [False, True])
def test_original_multiturn_state_question_keeps_needs_sources_and_no_discovery(agent, monkeypatch, native):  # noqa: F811
    runtime(agent, monkeypatch, native)
    calls, measured = sources(agent, monkeypatch, 1)
    turns = json.loads((Path(__file__).parent / 'fixtures' / 'original_C39_N_state_question.json').read_text())
    previous = None
    for turn in turns[:3]:
        previous = submit(agent, turn, previous)
        assert previous['conversation_agent']['final_answer_valid'], previous
    before = len(agent.calls), len(calls)
    mid = uuid4().hex
    body = submit(agent, turns[3], previous, mid=mid)
    assert body['conversation_agent']['final_answer_valid'], body
    assert len(agent.calls) == before[0] + 1 and len(calls) == before[1]
    assert not measured and body['recommendation'] is None and body['search_result'] is None
    assert body['preference_state']['values'] == previous['preference_state']['values']
    assert body['reply'].startswith(turns[3]['proposals'][0]['proposal']['reply'])
    completion = next(e.payload for e in events_for(agent, body) if e.event_type == 'agent.task_completion')
    assert completion['status'] == 'delivered' and not completion['pending_goal_obligations'], completion
    cold, _ = cold_and_replay(agent, turns[3], previous, body, mid, (len(agent.calls), len(calls)))
    assert len(cold.historical_candidate_refs) >= 2
    assert cold.preferences.model_dump(mode='json') == body['preference_state']
    assert len(agent.calls) == before[0] + 1 and len(calls) == before[1]

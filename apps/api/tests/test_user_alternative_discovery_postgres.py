"""Original four-turn user journey through the actual HTTP/persistence lifecycle."""
import json
from pathlib import Path
from uuid import uuid4

import pytest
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
from test_task_composition_v2_postgres import runtime_for


@pytest.mark.parametrize('transport', ['json', 'native', 'responses'])
def test_original_user_four_turns_progress_without_rejected_understanding(agent, monkeypatch, transport):  # noqa: F811
    if transport == 'json':
        runtime_for(agent, monkeypatch)
    elif transport == 'native':
        qualified_runtime(agent, monkeypatch, native=True)
    else:
        actual_responses(agent, monkeypatch)
    _, calls, _ = install_inventory_io(agent, monkeypatch)
    turns = json.loads((Path(__file__).parent/'fixtures/original_user_alternative_discovery_097.json').read_text())
    revision = 0
    for i, turn in enumerate(turns):
        agent.actions.append(turn['proposal'])
        mid = uuid4().hex
        response = post(agent, turn['message'], revision=revision, message_id=mid)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body['conversation_agent']['final_answer_valid'], body
        assert body['conversation_agent']['model_calls'] == 1, body
        assert 'TASK.UNACCEPTED_UNDERSTANDING' not in body['conversation_agent']['errors']
        if i == 3:
            assert any(e.event_type == 'tool.authorized' and e.payload['tool'] == 'listings.search'
                for e in events_for(agent, body)), body
            assert '暂时没能处理' not in body['reply']
            before = (len(agent.calls), len(calls))
            replay = post(agent, turn['message'], revision=revision, message_id=mid)
            assert replay.json()['replayed'] and replay.json()['reply'] == body['reply']
            assert before == (len(agent.calls), len(calls))
        revision = body['preference_revision']
    values = {v['field']:v['value'] for v in body['preference_state']['values']}
    assert values['household.occupants'] == 1
    assert values['rental_mode'] == 'shared'
    assert any(v['value'] == 1500 for v in body['preference_state']['values'] if 'budget' in v['field'])

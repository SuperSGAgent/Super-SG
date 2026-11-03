"""Independent current public-place read, real workflow persistence and replay."""
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_dynamic_places import point
from test_factual_answer_repair_postgres import runtime
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_rental_task_lifecycle_v2_postgres import events_for
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_composition_v2_postgres import runtime_for
from test_task_purpose_v2_binding import proposal

from api.persistence.models import RentalWorkflowToolRun
from api.services import conversation_tools, dynamic_places
from api.services.conversation_context import load_conversation_context


@pytest.mark.parametrize('transport', ['json', 'native', 'responses'])
@pytest.mark.parametrize('cite_observation', [False, True])
def test_explicit_place_effect_survives_pause_without_housing_or_route_io(agent, monkeypatch, transport, cite_observation):  # noqa: F811
    if transport == 'json':
        runtime_for(agent, monkeypatch)
    else:
        runtime(agent, monkeypatch, transport, first_input_tokens=50)
    calls = []
    def resolve(self, query):
        assert type(self.provider) is dynamic_places.DynamicPlaceLookup
        calls.append(query)
        return point('ONE-NORTH MRT STATION').model_copy(update={'query_text': query})
    monkeypatch.setattr(conversation_tools, 'address_provider', lambda: object())
    monkeypatch.setattr(dynamic_places.OwnedPlaceLookup, 'resolve', resolve)
    message = '暂停找房。请核实 One-North MRT 的公共参考点，不要计算路线。'
    goals = proposal('请核实 One-North MRT 的公共参考点', 'factual', place_query='One-North MRT')
    goals.update(control='pause', control_quote='暂停找房')
    initial = '将核实这个公共参考点。'
    final = '公共参考点不能当作具体公司的入口，公司的具体入口仍未核实。'
    agent.actions.extend([{'task_context': goals, 'reply': initial},
        {'reply': final, 'intent': 'advise', 'citations': ['source-1'] if cite_observation else []}])
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert calls == ['One-North MRT'], body
    assert body['conversation_agent']['model_calls'] == 2
    assert body['conversation_agent']['final_answer_valid'], body
    assert final in body['reply'] and initial not in body['reply']
    assert body['preference_state']['values'] == []
    with agent.factory() as session:
        rows = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [r.tool_name for r in rows] == ['places.lookup']
        assert rows[0].status == 'succeeded'
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
    events = events_for(agent, body)
    completion = next(e.payload for e in events if e.event_type == 'agent.task_completion')
    missing = completion['goals'][0]['missing']
    assert ('validated_place_lookup_delivery' in missing) is not cite_observation
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply']
    assert len(agent.calls) == 2 and calls == ['One-North MRT']
    assert len(events_for(agent, body)) == len(events)

"""Independent current public-place read, real workflow persistence and replay."""
import json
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
@pytest.mark.parametrize('save_needs', [False, True])
def test_explicit_place_effect_survives_pause_without_housing_or_route_io(agent, monkeypatch, transport, cite_observation, save_needs):  # noqa: F811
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
    changes = None
    if save_needs:
        message += '请保存月租预算2200新币。'
        goals['goals'].append({'kind': 'needs', 'actor': 'current_user', 'modality': 'request',
            'quote': '请保存月租预算2200新币'})
        changes = {'budget_ceiling_sgd': 2200}
    place_source = 'source-2' if save_needs else 'source-1'
    initial = '将核实这个公共参考点。'
    final = '公共参考点不能当作具体公司的入口，公司的具体入口仍未核实。'
    agent.actions.extend([{'task_context': goals, 'changes': changes, 'reply': initial},
        {'reply': final, 'intent': 'advise', 'citations': [place_source] if cite_observation else ['source-1'] if save_needs else []}])
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert calls == ['One-North MRT'], body
    assert body['conversation_agent']['model_calls'] == 2
    assert body['conversation_agent']['final_answer_valid'], body
    assert final in body['reply'] and initial not in body['reply']
    if save_needs:
        assert any(v['field'] == 'budget.max_monthly_sgd' and v['value'] == 2200
            for v in body['preference_state']['values'])
    else:
        assert body['preference_state']['values'] == []
    # Final authorship receives the actual handle/type relation even when a
    # preceding save has consumed source-1. A writer receipt is not place proof.
    packet = json.loads(agent.calls[-1]['messages'][0]['content'])
    assert set(packet['factual_citation_sources']) == {place_source}
    assert packet['factual_citation_sources'][place_source]['tool'] == 'places.lookup'
    with agent.factory() as session:
        rows = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert sorted(r.tool_name for r in rows) == (['places.lookup', 'preferences.propose'] if save_needs else ['places.lookup'])
        assert all(row.status == 'succeeded' for row in rows)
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

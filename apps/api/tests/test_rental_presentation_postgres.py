"""Fresh post-tool authorship, bounded failure, persistence and idempotent replay."""
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_factual_answer_repair_postgres import runtime
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_rental_task_lifecycle_v2_postgres import events_for, install_inventory_io
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_composition_v2_postgres import runtime_for
from test_task_purpose_v2_binding import proposal

from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.persistence.models import RentalPreferenceTurn
from api.services.conversation_context import load_conversation_context


@pytest.mark.parametrize('transport,failure', [('json', False), ('json', True),
    ('native', False), ('native', True), ('responses', False)])
def test_mixed_goal_authorship_follows_observations_without_reexecuting_tools(agent, monkeypatch, transport, failure):  # noqa: F811
    if transport == 'json':
        runtime_for(agent, monkeypatch)
    else:
        runtime(agent, monkeypatch, transport, first_input_tokens=50)
    _, calls, _ = install_inventory_io(agent, monkeypatch)
    message = '一个人住，预算最多1500，去NUS，请帮我找两个房间。另请解释普通房是否保证独立卫浴。'
    goals = proposal('请帮我找两个房间', requested_count=2)
    goals['goals'] += proposal('请解释普通房是否保证独立卫浴', 'factual')['goals']
    initial = '我会先查找房源，再解释房型。'
    final = '普通房通常指非主人房；这个名称本身不保证独立卫浴，应核对具体广告。'
    agent.actions.extend([
        {'task_context': goals, 'changes': {'occupants': 1, 'budget_ceiling_sgd': 1500, 'school': 'NUS'},
         'reply': initial},
        LLMRuntimeError(LLMErrorCode.TIMEOUT) if failure else {'reply': final, 'intent': 'advise'},
    ])
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    assert len(agent.calls) == 2, str([e.payload for e in events_for(agent, body)
        if e.event_type in {'agent.model_failed', 'agent.model_input_rejected'}])
    assert calls == ['preferences.propose', 'places.lookup', 'listings.search', 'commute.compare']
    assert initial not in body['reply']
    assert (final in body['reply']) is not failure
    proof = next(e.payload for e in events_for(agent, body) if e.event_type == 'agent.task_completion')
    assert proof['goals'][1]['status'] == ('partial' if failure else 'delivered')
    assert body['advisor']['candidate_ids']  # Housing evidence survives author failure.
    with agent.factory() as session:
        stored = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
        assert stored.assistant_reply == body['reply']
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply']
    assert len(agent.calls) == 2 and len(calls) == 4

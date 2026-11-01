"""An unobserved model outcome remains in doubt, never a second reservation."""
import json
from uuid import uuid4

import pytest
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import events_for, qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal


@pytest.mark.parametrize('typed_candidate_first', [False, True])
def test_unknown_generation_does_not_redispatch_or_turn_into_internal_error(
    agent, monkeypatch, typed_candidate_first,  # noqa: F811 - imported pytest fixture
):
    qualified_runtime(agent, monkeypatch)
    message = '一个人住，预算最多1500，请帮我找两个房间，并比较去NUS的通勤。'
    if typed_candidate_first:
        context = proposal('请帮我找两个房间', requested_count=2)
        context['goals'] += proposal('比较去NUS的通勤', 'journey', journey_detail='duration')['goals']
        agent.actions.append({'task_context': context, 'journey': None,
            'changes': {'occupants': 1, 'budget_ceiling_sgd': 1500}})
    agent.actions.append(ValueError('CONTROLLED.RUNTIME_OUTCOME_NOT_OBSERVED'))
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == 1 + int(typed_candidate_first)
    assert not body['advisor']['candidate_ids'] and not body['recommendation']
    assert 'TASK.MODEL_RESERVATION_OUTCOME_UNKNOWN' in body['conversation_agent']['errors']
    events = events_for(agent, body)
    state = next(event.payload['state'] for event in reversed(events)
        if event.event_type == 'agent.rental_task_checkpoint')
    assert state['model_inflight'] and state['model_token_reservation'] > 0
    assert state['total_tokens'] == (73 if typed_candidate_first else 0)
    assert not state['nodes']
    assert next(event.payload for event in events if event.event_type == 'agent.task_completion')['status'] != 'delivered'
    before = len(agent.calls)
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == before
    assert '查到了候选' not in json.dumps(body, ensure_ascii=False)

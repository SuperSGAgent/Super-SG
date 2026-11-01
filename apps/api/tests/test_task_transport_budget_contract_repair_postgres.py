"""Serving-only transport repair controls; no real model or provider calls."""
import json
from uuid import uuid4

from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import (
    events_for,
    install_inventory_io,
    qualified_runtime,
)
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.llm.contracts import LLMErrorCode, LLMRuntimeError


def test_missing_trip_proposal_can_be_repaired_without_fake_origin_or_extra_tools(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    rows, calls, measured = install_inventory_io(agent, monkeypatch)
    message = '一个人住，预算最多1500，去NUS，请帮我找两个房间，并比较去NUS的通勤。'
    personal = proposal('请帮我找两个房间', requested_count=2)
    ambiguous = json.loads(json.dumps(personal))
    ambiguous['goals'] += proposal('比较去NUS的通勤', 'journey', journey_detail='duration')['goals']
    changes = {'occupants': 1, 'budget_ceiling_sgd': 1500, 'school': 'NUS'}
    agent.actions.extend([{'task_context': ambiguous, 'changes': changes, 'journey': None},
        # The actual corrective wire retains the whole typed base server-side;
        # unchanged accepted-shaped fields are not a new corrective edit.
        {'task_context': personal}])
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == 2 and body['conversation_agent']['total_tokens'] == 146
    assert json.loads(agent.calls[1]['messages'][0]['content'])['task_correction']['lane'] == 'typed_proposal'
    assert calls == ['preferences.propose', 'places.lookup', 'listings.search', 'commute.compare']
    assert set(measured) == {row.listing_id for row in rows}
    events = events_for(agent, body)
    rejected = [event.payload for event in events if event.event_type == 'agent.task_visible_proposal'
        and event.payload['status'] == 'rejected']
    assert rejected[0]['issues'][0]['reason'] == 'TASK.JOURNEY_SCOPE_UNRESOLVED'
    accepted = [event.payload['state'] for event in events if event.event_type == 'agent.rental_task_checkpoint'
        and event.payload['reason'] == 'model_accepted'][-1]
    assert [goal['kind'] for goal in accepted['purpose']['goals']] == ['personal_comparison']
    assert all(node['tool'] != 'journey.plan' for node in accepted['nodes'])
    assert post(agent, message, message_id=mid).json()['replayed']
    assert len(agent.calls) == 2 and len(calls) == 4


def test_preference_model_receipt_omits_only_current_duplicate_state_and_keeps_durable_full_result(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    _, calls, _ = install_inventory_io(agent, monkeypatch)
    message = '一个人住，预算最多1500，去NUS，不需要做饭，请帮我找两个房间。'
    agent.actions.extend([{'task_context': proposal('请帮我找两个房间', requested_count=2),
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1500, 'school': 'NUS', 'cooking_required': True}},
        LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert calls == ['preferences.propose'] and len(agent.calls) == 2
    messages = agent.calls[1]['messages']
    packet = json.loads(messages[0]['content'])
    compiler = next(json.loads(item['content']) for item in messages if item['role'] == 'user'
        and item['content'].startswith('{"compiled_tool_results":'))
    receipt = compiler['compiled_tool_results'][0]['result']
    assert 'preferences' not in receipt and 'notes' not in receipt
    assert receipt['_model_receipt']['accepted_needs_revision'] == packet['accepted_needs']['revision']
    assert receipt['_model_receipt']['status'] == 'applied_staged_not_committed'
    assert {'field': 'cooking.required', 'action': 'set'} in packet['current_update_obligation']['unresolved']
    from sqlalchemy import select

    from api.persistence.models import RentalWorkflowToolRun
    with agent.factory() as session:
        tool = session.scalar(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == body['workflow_run_id']))
        assert tool.status == 'succeeded'
        assert 'preferences' in tool.result and 'notes' in tool.result
        assert '_rental_observation' in tool.result and '_model_receipt' not in tool.result
    events = events_for(agent, body)
    assert next(e.payload for e in events if e.event_type == 'agent.task_completion')['status'] != 'delivered'
    assert post(agent, message, message_id=mid).json()['replayed'] and len(agent.calls) == 2

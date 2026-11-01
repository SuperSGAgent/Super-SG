"""Actual same-writer persistence and replay; controlled model, no provider."""
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_composition_v2_postgres import runtime_for
from test_task_purpose_v2_binding import proposal

from api.domain.preferences import PreferenceState, PreferenceValue
from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowRun, UserTask
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize('contact', [False, True])
def test_original_COMP05_COMP16_invalid_bathroom_keeps_valid_group_obligation_and_replay(agent, monkeypatch, contact):  # noqa: F811
    state = PreferenceState(revision=1, values=(
        PreferenceValue(field='household.occupants', value=1, strength='hard',
            source_message_id='earlier', evidence_text='一个人住'),
        PreferenceValue(field='budget.max_monthly_sgd', value=1300, strength='hard',
            source_message_id='earlier', evidence_text='预算最多1300')))
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = state.model_dump(mode='json')
        task.preference_revision = 1
    runtime_for(agent, monkeypatch)
    calls = []
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        calls.append(call.tool)
        assert call.tool == 'preferences.propose', 'No matching/route allowed with unresolved requirement'
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    if contact:
        message = '我们夫妻两人，房租最多1800。现在暂停新搜索和路线，给我联系前的三个问题。'
        purpose = proposal('给我联系前的三个问题', 'contact_preparation')
        purpose.update(control='pause', control_quote='现在暂停新搜索和路线')
    else:
        message = '我们夫妻两人，房租总上限1800，水电另列。不要求独立卫浴。请按这些条件继续找两项。'
        purpose = proposal('请按这些条件继续找两项', requested_count=2)
    timeout = LLMRuntimeError(LLMErrorCode.TIMEOUT, generation=GenerationResult(content='{}',
        model='controlled-no-network', usage=GenerationUsage(total_tokens=73)))
    agent.actions.extend([{'task_context': purpose, 'changes': {'occupants': 2,
        'budget_ceiling_sgd': 1800, 'private_bathroom_required': True}}, timeout, timeout, timeout])
    mid = uuid4().hex
    response = post(agent, message, revision=1, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    assert values['household.occupants'] == 2 and values['budget.max_monthly_sgd'] == 1800
    assert 'private_bathroom.required' not in values
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        stored = PreferenceState.model_validate(task.preference_state)
        assert {v.field.value: v.value for v in stored.values} == values
        run = session.get(RentalWorkflowRun, UUID(body['workflow_run_id']))
        assert run.time_budget_ms == 40000 and run.max_tool_calls == 4
        events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id).order_by(RentalWorkflowEvent.sequence)))
        current = [event.payload['state'] for event in events if event.event_type == 'agent.rental_task_checkpoint'][-1]
        assert {'field': 'private_bathroom.required', 'action': 'set'} in current['update_obligation']['unresolved']
        assert current['search_paused'] is contact
        assert any(event.event_type == 'agent.task_requirement_groups' and event.payload.get('rejected_targets')
            for event in events)
    assert calls == ['preferences.propose']
    assert 'TASK_COMPLETE' not in body['advisor']['reason_codes'] and not body['advisor']['candidate_ids']
    if contact:
        assert '租期' in body['reply'] and '费用' in body['reply']
    before = len(agent.calls), tuple(calls)
    replay = post(agent, message, revision=1, message_id=mid).json()
    assert replay['replayed'] and replay['reply'] == body['reply']
    assert replay['preference_state'] == body['preference_state']
    assert before == (len(agent.calls), tuple(calls))

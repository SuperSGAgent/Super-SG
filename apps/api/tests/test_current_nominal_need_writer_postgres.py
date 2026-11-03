"""Frozen original intake proposals save in one model call; no provider traffic."""
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_current_nominal_need_writer import CASES
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.persistence.models import RentalWorkflowEvent, RentalWorkflowToolRun, UserTask


@pytest.mark.parametrize('case', CASES, ids=lambda case: case['id'])
def test_original_intake_is_not_stuck_on_valid_nominal_profile_or_signed_optional_choices(agent, monkeypatch, case):  # noqa: F811
    from api.services.conversation_tools import ConversationTools
    qualified_runtime(agent, monkeypatch)
    execute = ConversationTools.execute
    attempts = []
    def actual(self, call, **kwargs):
        attempts.append(call.tool)
        if call.tool == 'places.lookup':
            return {'status': 'failed', 'query': call.query, 'code': 'TEST.PLACE_UNAVAILABLE'}
        assert call.tool == 'preferences.propose', 'The fixture allows no live provider/search work'
        return execute(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', actual)
    quote = ('请按这些条件实际查房，比较有来源依据的选择' if case['id'] == 'F1'
        else '请实际查房并比较有证据的候选')
    agent.actions.append({'task_context': proposal(quote), 'changes': case['initial_changes'], 'reply': ''})
    mid = uuid4().hex
    response = post(agent, case['message'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == 1 and attempts == ['preferences.propose', 'places.lookup']
    assert body['profile'] == 'professional'
    assert 'TASK.REQUIREMENT_PROPOSAL_UNRESOLVED' not in body['conversation_agent']['errors']
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        values = {value['field']: value['value'] for value in task.preference_state['values']}
        assert values['policy.visitors'] == 'not_required' and values['cooking.required'] is False
        assert values['budget.max_monthly_sgd'] == (2500 if case['id'] == 'F1' else 2000)
        groups = list(session.scalars(select(RentalWorkflowEvent.payload).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.task_requirement_groups')))
        assert groups and all(not group['rejected_targets'] for group in groups)
        tools = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert len(tools) == 2
    replay = post(agent, case['message'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert len(agent.calls) == 1 and attempts == ['preferences.propose', 'places.lookup']

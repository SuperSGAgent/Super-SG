"""Original MNO changes committed by actual v2 HTTP; scripted runtime, no provider."""
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_room_boolean_composition_writer import CASES
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.persistence.models import (
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowToolRun,
    UserTask,
)


@pytest.mark.parametrize('case', CASES, ids=lambda c: c['id'])
@pytest.mark.parametrize('key', ['initial_changes', 'correction_changes'])
def test_actual_room_proposals_commit_cold_read_and_replay(agent, monkeypatch, case, key):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    prior = case['prior_state']
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = prior
        task.preference_revision = prior['revision']
        task.conversation_turn_sequence = len(case['reports'])
        for sequence, message in enumerate(case['reports'], 1):
            session.add(RentalPreferenceTurn(task_id=agent.task, client_message_id=f'prior-{sequence}',
                request_hash='a'*64, sequence=sequence, base_preference_revision=0,
                resulting_preference_revision=prior['revision'], user_message=message,
                assistant_reply='', patch={}, preference_state=prior, response_payload={}, model='saved-original-report'))
    agent.actions.append({'task_context':proposal(case['message'], 'needs'),
        'changes':case[key], 'reply':''})
    mid = uuid4().hex
    response = post(agent, case['message'], revision=prior['revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    fields = {'private_bathroom.required': False, 'landlord_resident.accepted': True}
    if case['id'] == 'M':
        fields['utilities_included.required'] = False
    assert len(agent.calls) == 1
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        values = {v['field']:v for v in task.preference_state['values']}
        for field, value in fields.items():
            assert values[field]['value'] is value
            assert values[field]['source_message_id'] == mid
            assert case['message'][slice(*values[field]['evidence_span'])] == values[field]['evidence_text']
        events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'])))
        groups = [e.payload for e in events if e.event_type == 'agent.task_requirement_groups']
        assert groups and not set(fields).intersection(t['field'] for g in groups for t in g['rejected_targets'])
        runs = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [r.tool_name for r in runs] == ['preferences.propose']
    replay = post(agent, case['message'], revision=prior['revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed'] and len(agent.calls) == 1

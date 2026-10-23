
"""Unified advisor must preserve atomicity on internal failures, not repair text."""
import pytest
from rental_chat_test_support import postgres_engine as postgres_engine  # noqa: PLC0414
from sqlalchemy import select
from test_conversation_agent_postgres import (
    agent as agent,  # noqa: PLC0414
)
from test_conversation_agent_postgres import (
    post,
)

from api.persistence.models import RentalWorkflowRun, UserTask
from api.services.rental_preferences import RentalPreferenceService


@pytest.mark.parametrize('stage',['generation','commit'])
def test_internal_failure_rolls_back_finishes_and_can_retry_original_id(agent,monkeypatch,stage):
    agent.actions.append(ValueError('synthetic internal failure') if stage=='generation' else {'action':'answer','reply':'你好，可以先说说需求。'})
    original=RentalPreferenceService.commit
    if stage=='commit':
        def broken(*args,**kwargs):raise ValueError('synthetic commit failure')
        monkeypatch.setattr(RentalPreferenceService,'commit',broken)
    r=post(agent,'你好',message_id='internal-failure')
    assert r.status_code==500
    with agent.factory() as s:
        task=s.get(UserTask,agent.task);assert task.preference_revision==0 and task.preference_state['values']==[]
        runs=list(s.scalars(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id==agent.task)))
        assert len(runs)==1 and runs[0].status=='failed' and runs[0].last_error_code=='WORKFLOW.INTERNAL_ERROR'
    monkeypatch.setattr(RentalPreferenceService,'commit',original)
    agent.actions.append({'action':'answer','reply':'你好，我们可以继续找房。'})
    retry=post(agent,'你好',message_id='internal-failure')
    assert retry.status_code==200 and retry.json()['conversation_agent']['final_answer_valid']

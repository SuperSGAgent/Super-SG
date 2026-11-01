"""Owned reset producer -> process death -> fresh restore; local DB only."""
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.persistence.models import (
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
    UserTask,
)


@pytest.mark.parametrize('corrupt,sequence',[(False,False),(True,False),(False,True)])
def test_owned_committed_reset_restores_current_actor_or_rejects_foreign_snapshot(agent,monkeypatch,corrupt,sequence):  # noqa: F811
    qualified_runtime(agent,monkeypatch)
    old='我在帮爸爸了解租房，我本人不会搬进去。请先问爸爸最关键的一项。'
    agent.actions.append({'task_context':proposal('请先问爸爸最关键的一项','needs'),
        'reply':'爸爸的房租上限是多少？'})
    first=post(agent,old)
    assert first.status_code==200,first.text
    base=first.json()['preference_revision']
    with agent.factory() as session:
        schema=session.connection().exec_driver_sql('select current_schema()').scalar_one()
    mid=uuid4().hex
    message='重新开始找房。我是上班族，房租上限1400。'
    case={'schema':schema,'owner':USER_ID,'task_id':str(agent.task),'message_id':mid,
        'message':message,'base_revision':base,'mode':'crash_result','sequence':sequence}
    env={**os.environ,'RESET_RESTORE_PROCESS_CASE':json.dumps(case)}
    worker=Path(__file__).with_name('task_reset_restore_sequence_process_worker.py')
    first_process=subprocess.run([sys.executable,str(worker)],env=env,capture_output=True,text=True,timeout=20,check=False)
    assert first_process.returncode==73,first_process.stdout+first_process.stderr
    with agent.factory.begin() as session:
        run=session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id==agent.task,
            RentalWorkflowRun.client_message_id==mid))
        deadline=run.deadline_at
        assert run.tool_calls_used==(2 if sequence else 1)
        usage=list(session.scalars(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id==run.id,
            RentalWorkflowEvent.event_type=='model.completed')))
        assert len(usage)==1 and usage[0].payload['usage']['total_tokens']==73
        tools=list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id==run.id).order_by(RentalWorkflowToolRun.created_at)))
        tool=tools[0]
        assert tool.status=='succeeded' and tool.result['context_reset'] is True
        assert tool.result['_rental_observation']['fields']['context_reset'] is True
        if sequence:
            assert len(tools)==2
            assert tools[1].status=='succeeded' and tools[1].result['context_reset'] is False
            assert tools[1].result['_rental_observation']['fields']['context_reset'] is True
        assert session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id==agent.task,
            RentalPreferenceTurn.client_message_id==mid)) is None
        if corrupt:
            result=json.loads(json.dumps(tool.result));result['_rental_observation']['owner_id']='foreign';tool.result=result
        run.lease_expires_at=datetime.now(UTC)-timedelta(seconds=1)
        run_id=run.id
    env['RESET_RESTORE_PROCESS_CASE']=json.dumps({**case,'mode':'resume'})
    second=subprocess.run([sys.executable,str(worker)],env=env,capture_output=True,text=True,timeout=20,check=False)
    if corrupt:
        assert second.returncode!=0
        assert 'TASK.COMMITTED_OBSERVATION_NOT_OWNED' in second.stderr
    else:
        assert second.returncode==0,second.stdout+second.stderr
        result=json.loads(second.stdout)
        assert result['model_calls_in_process']==0
        body=result['response']
        assert body['profile']=='professional'
        assert next(v['value']for v in body['preference_state']['values']if v['field']=='budget.max_monthly_sgd')==1400
        assert body['conversation_agent']['model_calls']==1 and body['conversation_agent']['total_tokens']==73
        assert body['conversation_agent']['tool_calls']==(2 if sequence else 1)
        assert post(agent,message,revision=base,message_id=mid).json()['replayed']
        assert len(agent.calls)==1
    with agent.factory() as session:
        run=session.get(RentalWorkflowRun,run_id)
        assert run.tool_calls_used==(2 if sequence else 1)
        usage=list(session.scalars(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id==run.id,
            RentalWorkflowEvent.event_type=='model.completed')))
        assert len(usage)==1 and usage[0].payload['usage']['total_tokens']==73
        assert all(t.status=='succeeded' for t in session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id==run_id)))
        if not corrupt:
            assert run.deadline_at==deadline
        else:
            task=session.get(UserTask,agent.task)
            assert task.preference_state['profile']=='general'
            assert not task.preference_state['values']

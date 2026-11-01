"""Bounded correction HTTP/process checks; real isolated DB, no live provider."""
import json
import os
import subprocess
import sys
from dataclasses import replace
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
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
    UserTask,
)
from api.routes import rental_chat

MESSAGE='我想更新需求。预算最多1400。我需要做饭。'


def configure(client,monkeypatch):
    qualified_runtime(client,monkeypatch)
    original=rental_chat.resolve_agent_release_plan
    def resolve(*a,**kw):
        value=original(*a,**kw)
        return replace(value,served=replace(value.served,policy={**value.served.policy,
            'conversation_route_tool_enabled':True}))
    monkeypatch.setattr(rental_chat,'resolve_agent_release_plan',resolve)


def first_proposal(typed):
    goal=proposal('我想更新需求','needs')
    if typed:
        goal['goals'].append({**goal['goals'][0],'kind':'journey','journey_detail':'duration'})
    return {'task_context':goal,'changes':{'budget_ceiling_sgd':1400,'cooking_required':False,
        'evidence_clauses':{'budget_ceiling_sgd':1,'cooking_required':2}}}


def correction():
    return {'task_context':proposal('我想更新需求','needs'),
        'changes':{'cooking_required':True,'evidence_clauses':{'cooking_required':2}}}


@pytest.mark.parametrize('typed',[True,False])
def test_http_correction_zero_apply_or_pending_delta_and_exact_replay(agent,monkeypatch,typed):  # noqa: F811
    configure(agent,monkeypatch)
    agent.actions.extend([first_proposal(typed),correction()])
    # List subclass observes actual committed rows BEFORE second model reply.
    class Actions(list):
        def pop(self,index=0):
            if len(self)==1:
                with agent.factory() as session:
                    rows=list(session.scalars(select(RentalWorkflowToolRun).where(
                        RentalWorkflowToolRun.task_id==agent.task)))
                    assert len(rows)==(0 if typed else 1)
                    if rows:
                        assert rows[0].status=='succeeded'
            return super().pop(index)
    agent.actions=Actions(agent.actions)
    # qualified_runtime closes over client.actions dynamically.
    mid=uuid4().hex
    response=post(agent,MESSAGE,message_id=mid)
    assert response.status_code==200,response.text
    body=response.json()
    values={item['field']:item['value'] for item in body['preference_state']['values']}
    assert values['budget.max_monthly_sgd']==1400 and values['cooking.required'] is True
    assert body['conversation_agent']['model_calls']==2
    assert body['conversation_agent']['tool_calls']==(1 if typed else 2)
    with agent.factory() as session:
        run=session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id==agent.task))
        checkpoint=list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==run.id,RentalWorkflowEvent.event_type=='agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence)))[-1].payload
        calls=checkpoint['state']['proposed_actions']
        fields=[operation['f'] for call in calls for operation in call.get('operations',())]
        assert fields.count('budget.max_monthly_sgd')==1
        assert fields.count('cooking.required')==1
        assert run.tool_calls_used==(1 if typed else 2)
    assert post(agent,MESSAGE,message_id=mid).json()['replayed']
    assert len(agent.calls)==2


@pytest.mark.parametrize('case',['cold_typed','cold_pending','foreign','inflight'])
def test_fresh_process_scope_or_inflight_never_reexecutes_old_nodes(agent,monkeypatch,case):  # noqa: F811
    configure(agent,monkeypatch)
    with agent.factory() as session:
        schema=session.connection().exec_driver_sql('select current_schema()').scalar_one()
    mid=uuid4().hex
    data={'schema':schema,'owner':USER_ID,'task_id':str(agent.task),'message_id':mid,
        'message':MESSAGE,'case':case,'mode':'producer'}
    env={**os.environ,'TASK_CORRECTION_PROCESS_CASE':json.dumps(data)}
    worker=Path(__file__).with_name('task_correction_process_worker.py')
    producer=subprocess.run([sys.executable,str(worker)],env=env,capture_output=True,text=True,timeout=20,check=False)
    assert producer.returncode==(72 if case=='inflight' else 74),producer.stdout+producer.stderr
    with agent.factory.begin() as session:
        run=session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id==agent.task))
        deadline=run.deadline_at
        event=list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==run.id,RentalWorkflowEvent.event_type=='agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence)))[-1]
        saved=event.payload
        assert saved['task_correction'] is not None
        assert saved['state']['model_inflight']==(case=='inflight')
        assert run.tool_calls_used==(1 if case=='cold_pending' else 0)
        if case=='foreign':
            changed=json.loads(json.dumps(saved))
            changed['task_correction']['metadata']['binding']['owner_id']='foreign'
            event.payload=changed
        run.lease_expires_at=datetime.now(UTC)-timedelta(seconds=1)
        run_id=run.id
    env['TASK_CORRECTION_PROCESS_CASE']=json.dumps({**data,'mode':'resume'})
    resume=subprocess.run([sys.executable,str(worker)],env=env,capture_output=True,text=True,timeout=20,check=False)
    if case=='foreign':
        assert resume.returncode!=0 and 'TASK.CORRECTION_STALE_BINDING' in resume.stderr
    else:
        assert resume.returncode==0,resume.stdout+resume.stderr
        result=json.loads(resume.stdout)
        if case=='inflight':
            assert result['model_calls_in_process']==0 and result['executed_actions']==[]
            assert 'TASK.MODEL_RESERVATION_OUTCOME_UNKNOWN' in result['response']['conversation_agent']['errors']
        else:
            assert result['model_calls_in_process']==1
            assert len(result['executed_actions'])==1
            fields=[op['f'] for op in result['executed_actions'][0]['operations']]
            assert fields==(['cooking.required'] if case=='cold_pending' else ['budget.max_monthly_sgd','cooking.required'])
            values={v['field']:v['value'] for v in result['response']['preference_state']['values']}
            assert values['budget.max_monthly_sgd']==1400 and values['cooking.required'] is True
            assert post(agent,MESSAGE,message_id=mid).json()['replayed']
            assert len(agent.calls)==0
    with agent.factory() as session:
        run=session.get(RentalWorkflowRun,run_id)
        assert run.deadline_at==deadline
        completed=list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==run.id,RentalWorkflowEvent.event_type=='model.completed')))
        expected=2 if case in {'cold_typed','inflight'} else 3 if case=='cold_pending' else 1
        assert len(completed)==(1 if case=='inflight' else expected)
        if case in {'foreign','inflight'}:
            assert not session.get(UserTask,agent.task).preference_state['values']

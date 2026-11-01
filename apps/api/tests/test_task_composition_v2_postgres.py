"""Actual current v2 composition transactions; no live model/provider."""
import json
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import (
    install_inventory_io,
    qualified_runtime,
)
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.domain.conversation_agent import UpdatePreferences
from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowRun
from api.routes import rental_chat


def runtime_for(client, monkeypatch):
    qualified_runtime(client, monkeypatch)
    class Runtime:
        def __init__(self, release):
            pass
        def generate_structured(self, **kwargs):
            client.calls.append(kwargs)
            assert kwargs['prompt_role'] == 'rental_task_v2'
            assert kwargs['max_output_tokens'] == 800
            value = client.actions.pop(0)
            if isinstance(value, LLMRuntimeError):
                raise value
            observed = GenerationResult(content=json.dumps(value, ensure_ascii=False),model='controlled-no-network',
                usage=GenerationUsage(input_tokens=50,output_tokens=23,total_tokens=73))
            try:
                parsed = kwargs['response_model'].model_validate(value)
            except ValidationError as exc:
                from api.llm.diagnostics import validation_issues
                raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,generation=observed,
                    validation_issues=validation_issues(exc,kwargs['response_model'])) from exc
            return SimpleNamespace(value=parsed,generation=observed)
    monkeypatch.setattr(rental_chat,'AgentRuntime',Runtime)


def actual_events(client, body):
    from test_rental_task_lifecycle_v2_postgres import events_for
    return events_for(client, body)


def test_personal_goal_valid_current_changes_compile_all_four_dependencies_once(agent, monkeypatch):  # noqa: F811
    runtime_for(agent,monkeypatch)
    rows,calls,measured = install_inventory_io(agent,monkeypatch)
    message = '一个人住，预算最多1500，去NUS，请帮我找两个房间。'
    agent.actions.append({'task_context':proposal('请帮我找两个房间',requested_count=2),
        'changes':{'occupants':1,'budget_ceiling_sgd':1500,'school':'NUS'},'reply':''})
    mid = uuid4().hex
    response = post(agent,message,message_id=mid)
    assert response.status_code == 200,response.text
    body = response.json()
    assert calls == ['preferences.propose','places.lookup','listings.search','commute.compare'],body
    assert set(measured)=={r.listing_id for r in rows}
    assert len(agent.calls)==1 and body['conversation_agent']['tool_calls']==4
    assert set(body['advisor']['candidate_ids'])=={str(r.listing_id)for r in rows}
    events = actual_events(agent,body)
    groups = [e.payload for e in events if e.event_type=='agent.task_requirement_groups']
    assert len(groups)==1 and not groups[0]['rejected_targets']
    admitted = next(e.payload for e in events if e.event_type=='agent.model_input_admitted')
    assert admitted['admitted'] and admitted['total_planned_bound']<=40000
    assert admitted['prompt_role']=='rental_task_v2'
    assert next(e.payload for e in events if e.event_type=='agent.task_completion')['status']=='delivered'
    assert post(agent,message,message_id=mid).json()['replayed'] and len(agent.calls)==1


def test_valid_group_saves_once_but_rejected_current_condition_blocks_dependent_search(agent, monkeypatch):  # noqa: F811
    runtime_for(agent,monkeypatch)
    from api.services.conversation_tools import ConversationTools
    calls=[];original=ConversationTools.execute
    def execute(self,call,**kwargs):
        calls.append(call.tool)
        assert isinstance(call,UpdatePreferences),'Rejected current dependency authorized a search'
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    message='一个人住，预算最多1500，去NUS，不需要做饭。请帮我找两个房间。'
    agent.actions.extend([{'task_context':proposal('请帮我找两个房间',requested_count=2),
        'changes':{'occupants':1,'budget_ceiling_sgd':1500,'school':'NUS','cooking_required':True},'reply':''},
        LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    response=post(agent,message)
    assert response.status_code==200,response.text
    body=response.json();events=actual_events(agent,body)
    assert calls==['preferences.propose'],body
    assert any(v['field']=='budget.max_monthly_sgd' and v['value']==1500 for v in body['preference_state']['values'])
    assert not any(v['field']=='cooking.required' and v['value'] is True for v in body['preference_state']['values'])
    groups=next(e.payload for e in events if e.event_type=='agent.task_requirement_groups')
    assert {'field':'cooking.required','action':'set'} in groups['rejected_targets']
    last=[e.payload['state']for e in events if e.event_type=='agent.rental_task_checkpoint'][-1]
    assert {'field':'cooking.required','action':'set'} in last['update_obligation']['unresolved']
    assert next(e.payload for e in events if e.event_type=='agent.task_completion')['status']=='partial'
    assert 'TASK_COMPLETE' not in body['advisor']['reason_codes']
    assert '房源线索已经找到' not in body['reply']


def test_pause_and_three_general_contact_questions_survive_missing_sources_without_fake_ids(agent,monkeypatch):  # noqa: F811
    runtime_for(agent,monkeypatch)
    message='现在暂停新找房和新路线。保留最后真正展示的两项，给我联系前最要紧的三个问题，没有两项就说明缺口。'
    foreign=str(uuid4())
    context=proposal('给我联系前最要紧的三个问题','contact_preparation')
    context['goals']+=proposal('保留最后真正展示的两项','explanation',listing_ids=[foreign])['goals']
    context.update(control='pause',control_quote='现在暂停新找房和新路线')
    agent.actions.append({'task_context':context,'reply':''})
    mid=uuid4().hex;response=post(agent,message,message_id=mid)
    assert response.status_code==200,response.text
    body=response.json();events=actual_events(agent,body)
    assert len(agent.calls)==1 and body['conversation_agent']['tool_calls']==0
    assert not body['advisor']['candidate_ids'] and foreign not in json.dumps(body)
    assert '空房' in body['reply'] or '是否仍可出租' in body['reply']
    for concept in ('租期','费用'):
        assert concept in body['reply'],body['reply']
    assert '暂停' in body['reply']
    final=[e.payload['state']for e in events if e.event_type=='agent.rental_task_checkpoint'][-1]
    assert final['search_paused'] and final['accepted_control']['action']=='pause'
    assert final['unresolved_goal_obligations'][0]['goal']['listing_ids']==[foreign]
    assert [g['kind']for g in final['purpose']['goals']]==['contact_preparation']
    proof=next(e.payload for e in events if e.event_type=='agent.task_completion')
    assert proof['status']=='partial'
    assert 'TASK_COMPLETE' not in body['advisor']['reason_codes']
    assert post(agent,message,message_id=mid).json()['replayed'] and len(agent.calls)==1


def test_pre_call_input_bound_refuses_oversized_prompt_without_model_reservation_or_execution(agent,monkeypatch):  # noqa: F811
    runtime_for(agent,monkeypatch)
    original=rental_chat.resolve_agent_release_plan
    def huge(*args,**kwargs):
        selected=original(*args,**kwargs)
        return replace(selected,served=replace(selected.served,behavior={'prompts':{'rental_task_v2':'x'*45000}}))
    monkeypatch.setattr(rental_chat,'resolve_agent_release_plan',huge)
    response=post(agent,'请帮我找两个房间。')
    assert response.status_code==200,response.text
    body=response.json();events=actual_events(agent,body)
    assert agent.calls==[] and body['conversation_agent']['model_calls']==0
    assert body['conversation_agent']['tool_calls']==0 and body['conversation_agent']['total_tokens']==0
    assert not any(e.event_type=='model.completed'for e in events)
    rejected=next(e.payload for e in events if e.event_type=='agent.model_input_rejected')
    assert not rejected['admitted'] and rejected['total_planned_bound']>40000
    assert 'TASK_COMPLETE' not in body['advisor']['reason_codes']
    with agent.factory()as session:
        run=session.get(RentalWorkflowRun,body['workflow_run_id'])
        assert run.time_budget_ms==40000 and run.tool_calls_used==0


def test_valid_current_budget_commits_once_while_unrelated_invalid_single_source_comparison_stays_pending(agent,monkeypatch):  # noqa: F811
    from test_rental_owned_comparison_postgres import setup_displayed
    from test_task_rejection_v2_postgres import read_message

    from api.services.conversation_tools import ConversationTools
    rows,first=setup_displayed(agent,monkeypatch)
    runtime_for(agent,monkeypatch)
    before=len(agent.calls)
    calls=[];original=ConversationTools.execute
    def execute(self,call,**kwargs):
        calls.append(call.tool)
        assert call.tool=='preferences.propose','Unbound comparison granted source/search/route execution'
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    message,context=read_message('owned_comparison',[str(rows[0].listing_id)])
    agent.actions.append({'task_context':context,'changes':{'budget_ceiling_sgd':900},'reply':''})
    mid=uuid4().hex;response=post(agent,message,revision=first['preference_revision'],message_id=mid)
    assert response.status_code==200,response.text
    body=response.json();events=actual_events(agent,body)
    assert calls==['preferences.propose'] and len(agent.calls)-before==1
    assert next(v['value']for v in body['preference_state']['values']if v['field']=='budget.max_monthly_sgd')==900
    assert not body['advisor']['candidate_ids']
    state=[e.payload['state']for e in events if e.event_type=='agent.rental_task_checkpoint'][-1]
    assert state['search_paused'] and state['unresolved_goal_obligations']
    assert next(e.payload for e in events if e.event_type=='agent.task_completion')['status']=='partial'
    assert post(agent,message,revision=first['preference_revision'],message_id=mid).json()['replayed']
    assert calls==['preferences.propose'] and len(agent.calls)-before==1


@pytest.mark.parametrize('cut',['model','contact'])
def test_fresh_process_preserves_reserved_input_or_valid_pause_pending_goal_without_reexecution(postgres_engine,cut):  # noqa: F811
    import os
    import subprocess
    import sys
    from datetime import UTC, datetime, timedelta
    from pathlib import Path

    from rental_chat_test_support import USER_ID
    from sqlalchemy.orm import sessionmaker

    from api.domain.preferences import PreferenceState
    from api.persistence.models import UserTask
    factory=sessionmaker(bind=postgres_engine,expire_on_commit=False)
    task,mid=uuid4(),uuid4().hex
    with postgres_engine.connect()as connection:
        schema=connection.exec_driver_sql('select current_schema()').scalar_one()
    with factory.begin()as session:
        session.add(UserTask(id=task,user_id=USER_ID,task_type='find_home',status='active',title='v2 composition bounded process',state={},revision=1,
            preference_state=PreferenceState().model_dump(mode='json'),preference_revision=0,conversation_turn_sequence=0))
    case={'schema':schema,'owner':USER_ID,'task_id':str(task),'message_id':mid,'missing_id':str(uuid4()),
        'message':'暂停新搜索和路线。给我三个联系前的问题，并说明刚才两套广告缺口。','mode':'crash','cut':cut}
    env={**os.environ,'TASK_COMPOSITION_PROCESS_CASE':json.dumps(case)}
    worker=Path(__file__).with_name('task_composition_v2_process_worker.py')
    first=subprocess.run([sys.executable,str(worker)],env=env,capture_output=True,text=True,timeout=15,check=False)
    assert first.returncode==(75 if cut=='model'else 76),first.stdout+first.stderr
    with factory.begin()as session:
        run=session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id==task))
        deadline=run.deadline_at
        checkpoint=session.scalar(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id==run.id,
            RentalWorkflowEvent.event_type=='agent.rental_task_checkpoint').order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        state=checkpoint.payload['state']
        assert state['model_calls']==1 and run.tool_calls_used==0
        if cut=='model':
            assert state['model_inflight'] and state['model_token_reservation']>800 and state['total_tokens']==0
        else:
            assert not state['model_inflight'] and state['model_token_reservation']==0
            assert state['search_paused'] and state['unresolved_goal_obligations'] and state['total_tokens']==73
        run.lease_expires_at=datetime.now(UTC)-timedelta(seconds=1)
    env['TASK_COMPOSITION_PROCESS_CASE']=json.dumps({**case,'mode':'resume'})
    second=subprocess.run([sys.executable,str(worker)],env=env,capture_output=True,text=True,timeout=15,check=False)
    assert second.returncode==0,second.stdout+second.stderr
    actual=json.loads(second.stdout);body=actual['response']
    assert actual['model_calls_in_process']==0 and body['conversation_agent']['model_calls']==1
    assert body['conversation_agent']['tool_calls']==0
    assert body['conversation_agent']['total_tokens']==(0 if cut=='model'else 73)
    assert 'TASK_COMPLETE' not in body['advisor']['reason_codes']
    if cut=='contact':
        assert '暂停' in body['reply'] and '租期' in body['reply'] and '费用' in body['reply']
    with factory()as session:
        run=session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id==task))
        assert run.deadline_at==deadline and run.tool_calls_used==0


@pytest.mark.parametrize('wrong_query',[False,True])
def test_bounded_place_proposal_uses_original_destination_and_existing_provider_identity(agent,monkeypatch,wrong_query):  # noqa: F811
    from test_dynamic_places import point

    from api.enrichment.domain import AddressResolution
    from api.persistence.models import RentalWorkflowToolRun
    from api.services import conversation_tools
    from api.services.conversation_tools import ConversationTools
    runtime_for(agent,monkeypatch)
    provider_calls=[];executed=[]
    good=point('KHOO TECK PUAT HOSPITAL')
    def resolve(query):
        provider_calls.append(query)
        return good if query=='Khoo Teck Puat Hospital' else AddressResolution(query_text=query,precision='unresolved',ambiguous=False)
    monkeypatch.setattr(conversation_tools,'address_provider',lambda:SimpleNamespace(resolve=resolve))
    original=ConversationTools.execute
    def execute(self,call,**kwargs):
        executed.append(call.tool)
        if call.tool=='listings.search':
            raise ValueError('TEST.NO_EXTERNAL_INVENTORY')
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    message='一个人住，预算最多1500，我在KTPH工作，请帮我找两个房间。'
    action={'task_context':proposal('请帮我找两个房间',requested_count=2),
        'changes':{'occupants':1,'budget_ceiling_sgd':1500,'workplace':'KTPH'},
        'place':{'tool':'places.lookup','query':'Orchard' if wrong_query else 'KTPH',
            'search_queries':['Orchard MRT','Khoo Teck Puat Hospital']},'reply':''}
    agent.actions.append(action)
    response=post(agent,message)
    assert response.status_code==200,response.text
    body=response.json()
    assert provider_calls==(['KTPH']if wrong_query else ['KTPH','Khoo Teck Puat Hospital']),body
    assert 'Orchard' not in provider_calls and 'Orchard MRT' not in provider_calls
    assert executed==(['preferences.propose','places.lookup']if wrong_query else ['preferences.propose','places.lookup','listings.search'])
    with agent.factory()as session:
        lookup=session.scalar(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id==body['workflow_run_id'],RentalWorkflowToolRun.tool_name=='places.lookup'))
        assert lookup.parameters['query']=='KTPH'
        assert lookup.result['query']=='KTPH'
        assert lookup.result['resolution']['query_text']=='KTPH'
        assert lookup.result['resolution_status']==('unresolved'if wrong_query else 'resolved_reference')
        if not wrong_query:
            assert lookup.result['rejected_search_queries']==['Orchard MRT']
            assert lookup.result['shared_task_reference'] is not None
    assert not body['advisor']['candidate_ids'] and 'TASK_COMPLETE' not in body['advisor']['reason_codes']


def test_typed_inventory_preview_before_budget_is_source_only_persisted_and_replayed(agent,monkeypatch):  # noqa: F811
    runtime_for(agent,monkeypatch)
    rows,calls,measured=install_inventory_io(agent,monkeypatch)
    message='先给我看两套广告原文，预算稍后再说。'
    agent.actions.append({'task_context':proposal('先给我看两套广告原文','source_browse',display_count=2),'reply':'可以先看广告原文，预算可以稍后确认。'})
    mid=uuid4().hex
    response=post(agent,message,message_id=mid)
    assert response.status_code==200,response.text
    body=response.json()
    assert calls==['listings.search','listings.detail','listings.detail'],body
    assert not measured and len(agent.calls)==1
    assert body['preference_state']['values']==[]
    assert body['advisor']['action']=='preview'
    assert set(body['advisor']['candidate_ids'])=={str(r.listing_id)for r in rows}
    assert body['recommendation']['confirmed_matches']==[] and body['recommendation']['alternatives']==[]
    for card in body['recommendation']['preview']:
        assert card['satisfied']==[] and card['why_suitable'] is None
    from test_rental_task_lifecycle_v2_postgres import events_for
    events=events_for(agent,body)
    assert next(e.payload for e in events if e.event_type=='agent.task_completion')['status']=='delivered'
    replay=post(agent,message,message_id=mid)
    assert replay.json()['replayed'] and replay.json()['recommendation']==body['recommendation']
    assert len(calls)==3 and len(agent.calls)==1


def test_typed_preview_cannot_implicitly_resume_paused_task(agent,monkeypatch):  # noqa: F811
    runtime_for(agent,monkeypatch)
    _rows,calls,measured=install_inventory_io(agent,monkeypatch)
    pause='现在暂停新找房和新路线。给我联系前的三个问题。'
    context=proposal('给我联系前的三个问题','contact_preparation')
    context.update(control='pause',control_quote='现在暂停新找房和新路线')
    agent.actions.append({'task_context':context,'reply':''})
    first=post(agent,pause)
    assert first.status_code==200,first.text
    message='先给我看两套广告原文，预算稍后再说。'
    agent.actions.append({'task_context':proposal('先给我看两套广告原文','source_browse',display_count=2),'reply':'可以先看广告原文，预算可以稍后确认。'})
    response=post(agent,message,revision=first.json()['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert not calls and not measured and body['advisor']['candidate_ids']==[]
    assert body['recommendation'] is None or not body['recommendation']['preview']

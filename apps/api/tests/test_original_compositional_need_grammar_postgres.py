"""Entire original model payloads, actual Responses encoding, SQL cold/replay."""
import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_original_compositional_need_grammar import ORIGINALS
from test_rental_task_lifecycle_v2_postgres import events_for, qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.config import settings
from api.llm import chatgpt_plan
from api.llm.runtime import AgentRuntime
from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun, UserTask
from api.routes import rental_chat
from api.services.conversation_context import load_conversation_context
from api.services.conversation_tools import ConversationTools


@pytest.fixture(autouse=True)
def no_external_http_before_app_fixture(monkeypatch):
    """Local ASGI/explicit MockTransport only, installed before agent creation."""
    def deny(request):
        raise AssertionError('No external HTTP permitted by writer regression')
    transport=httpx.MockTransport(deny)
    original_client=httpx.Client
    original_async_client=httpx.AsyncClient
    def client(*args,**kwargs):
        kwargs.setdefault('transport',transport)
        return original_client(*args,**kwargs)
    def async_client(*args,**kwargs):
        kwargs.setdefault('transport',transport)
        return original_async_client(*args,**kwargs)
    monkeypatch.setattr(httpx,'Client',client)
    monkeypatch.setattr(httpx,'AsyncClient',async_client)
    def no_generic(*args,**kwargs):
        raise AssertionError('No generic/unmocked external HTTP allowed')
    for name in ('request','get','post','put','patch','delete','head','options'):
        monkeypatch.setattr(httpx,name,no_generic)
    monkeypatch.setattr(chatgpt_plan,'ORIGIN','https://fixture.invalid')


def actual_responses(agent,monkeypatch):  # noqa: F811
    qualified_runtime(agent,monkeypatch)
    selected_release=rental_chat.resolve_agent_release_plan
    def release(*args,**kwargs):
        selected=selected_release(*args,**kwargs)
        endpoint=replace(selected.served.primary,base_url=chatgpt_plan.ORIGIN,model='gpt-6.1-sol',
            membership_authorized=True,provider_type='openai',api_key=None,api_key_env=None,
            capabilities={**selected.served.primary.capabilities,'chatgpt_plan':True,'json_schema':False,'json_object':True})
        return replace(selected,served=replace(selected.served,primary=endpoint))
    monkeypatch.setattr(rental_chat,'resolve_agent_release_plan',release)
    packets=[]
    def handler(request):
        assert str(request.url)==chatgpt_plan.ORIGIN+'/responses'
        packets.append(request.content)
        value=agent.actions.pop(0)
        body={'status':'completed','model':'gpt-6.1-sol','output':[{'type':'message',
            'content':[{'type':'output_text','text':json.dumps(value,ensure_ascii=False)}]}],
            'usage':{'input_tokens':50,'output_tokens':23,'total_tokens':73}}
        return httpx.Response(200,text='data: '+json.dumps({'type':'response.completed','response':body})+'\n\n')
    client=httpx.Client
    monkeypatch.setattr(chatgpt_plan.httpx,'Client',lambda **kwargs:client(**kwargs,transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(chatgpt_plan,'_access_token',lambda timeout:'fixture-no-network')
    def reject_generic(*args,**kwargs):
        raise AssertionError('Actual Responses fixture must never use generic/unmocked upstream POST')
    monkeypatch.setattr(httpx,'post',reject_generic)
    monkeypatch.setattr(settings,'CHATGPT_PLAN_LOCAL_ENABLED',True)
    monkeypatch.setattr(settings,'CHATGPT_PLAN_CREDENTIALS_FILE','fixture-not-read')
    monkeypatch.setattr(settings,'APP_ENV','test')
    class Runtime:
        def __init__(self,release):self.runtime=AgentRuntime(release)
        def generate_structured(self,**kwargs):
            agent.calls.append(kwargs)
            assert kwargs['max_output_tokens']==800
            return self.runtime.generate_structured(**kwargs)
    monkeypatch.setattr(rental_chat,'AgentRuntime',Runtime)
    return packets


def bounded_tools(monkeypatch):
    original=ConversationTools.execute
    calls=[]
    def execute(self,call,**kwargs):
        calls.append(call.tool)
        if call.tool=='places.lookup':
            return {'status':'succeeded','query':call.query,'resolution_status':'unresolved',
                'resolution':{'ambiguous':True,'candidates':[]}}
        assert call.tool=='preferences.propose','No live search/route/provider permitted in writer fixture'
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    return calls


@pytest.mark.parametrize('case',ORIGINALS,ids=lambda x:x['id'])
def test_original_complete_http_saves_and_cold_replay_is_inert(agent,monkeypatch,case):  # noqa: F811
    packets=actual_responses(agent,monkeypatch)
    calls=bounded_tools(monkeypatch)
    revision=0
    if case['id']=='M2_paused_budget2100':
        start=next(c for c in ORIGINALS if c['id']=='M2_initial')
        agent.actions.append(start['initial_proposal'])
        initial=post(agent,start['complete_user_message'])
        assert initial.status_code==200,initial.text
        agent.actions.append({'reply':'已暂停，条件保留。','changes':None,
            'task_context':proposal('刚才保存的找房条件都保留','needs')})
        pause=post(agent,'先停下来，不继续查房。刚才保存的找房条件都保留，我想过一会儿再决定。',
            revision=initial.json()['preference_revision'])
        assert pause.status_code==200,pause.text
        revision=pause.json()['preference_revision']
        with agent.factory()as session:
            assert load_conversation_context(session,user_id=USER_ID,task_id=agent.task).search_paused
    before=len(agent.calls),len(calls),len(packets)
    agent.actions.append(case['initial_proposal'])
    message=case['complete_user_message'];mid=uuid4().hex
    response=post(agent,message,revision=revision,message_id=mid)
    assert response.status_code==200,response.text
    body=response.json();errors=body['conversation_agent']['errors']
    if evidence:=os.environ.get('GRAMMAR_EVIDENCE_DIR'):
        out=Path(evidence);out.mkdir(parents=True,exist_ok=True)
        (out/(case['id']+'-response.private.json')).write_text(json.dumps(body,ensure_ascii=False,indent=2))
        (out/(case['id']+'-events.private.json')).write_text(json.dumps([
            {'type':e.event_type,'payload':e.payload}for e in events_for(agent,body)],ensure_ascii=False,indent=2,default=str))
    assert body['conversation_agent']['final_answer_valid'],body
    assert 'TASK.REQUIREMENT_PROPOSAL_UNRESOLVED'not in errors
    assert 'TASK.MODEL_INPUT_BUDGET_EXHAUSTED'not in errors and 'LLM.MALFORMED_RESPONSE'not in errors
    assert len(agent.calls)==before[0]+1 and len(packets)==before[2]+1
    assert json.loads(packets[-1])['input'][-1]=={'role':'user','content':message}
    assert json.loads(packets[-1])['text']['format']=={'type':'json_object'}
    values={v['field']:v['value']for v in body['preference_state']['values']}
    for field,value in case['expected_after_repair'].items():
        if field in {'budget.max_monthly_sgd','household.occupants','cooking.required','policy.visitors'}:
            assert values[field]==value
    events=events_for(agent,body)
    groups=[e.payload for e in events if e.event_type=='agent.task_requirement_groups']
    assert groups and all(not g['rejected_targets']for g in groups)
    admitted=next(e.payload for e in events if e.event_type=='agent.model_input_admitted')
    assert admitted['submitted_sha256']==hashlib.sha256(packets[-1]).hexdigest()
    assert admitted['total_planned_bound']<=40000 and admitted['token_limit']==40000
    if case['id']=='M2_paused_budget2100':
        assert calls[before[1]:]==['preferences.propose']
    else:
        assert calls[before[1]:]==['preferences.propose','places.lookup']
    with agent.factory()as session:
        cold=load_conversation_context(session,user_id=USER_ID,task_id=agent.task)
        assert cold.preferences.model_dump(mode='json')==body['preference_state']
        assert cold.search_paused is (case['id']=='M2_paused_budget2100')
        saved=session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.workflow_run_id==body['workflow_run_id']))
        assert saved.assistant_reply==body['reply']
        persisted=session.get(UserTask,agent.task)
        assert persisted.preference_state==body['preference_state']
        toolrows=list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id==body['workflow_run_id'])))
        assert all(t.tool_name in {'preferences.propose','places.lookup'}for t in toolrows)
    after=len(agent.calls),len(calls),len(packets),[e.id for e in events]
    replay=post(agent,message,revision=revision,message_id=mid)
    assert replay.status_code==200 and replay.json()['replayed']
    assert replay.json()['reply']==body['reply'] and replay.json()['preference_state']==body['preference_state']
    assert after==(len(agent.calls),len(calls),len(packets),[e.id for e in events_for(agent,body)])


@pytest.mark.parametrize('account',[
    '广告说：“实际就是我们两个人入住，房间月租总额最多3200新币。”',
    '假如实际就是我们两个人入住，房间月租总额最多3200新币。',
    '实际就是我朋友两个人入住，房间月租总额最多3200新币。',
    '以前就是我们两个人入住，房间月租总额最多3200新币。',
])
def test_unowned_original_count_cannot_commit_coupled_budget_via_http(agent,monkeypatch,account):  # noqa: F811
    packets=actual_responses(agent,monkeypatch)
    calls=bounded_tools(monkeypatch)
    message=account+'请保存我的实际条件。'
    output={'reply':'按实际情况处理，不引用他人的数量。',
        'task_context':proposal('请保存我的实际条件','needs'),
        'changes':{'occupants':2,'budget_ceiling_sgd':3200}}
    agent.actions.extend([output]*4)
    mid=uuid4().hex
    response=post(agent,message,message_id=mid)
    assert response.status_code==200,response.text
    body=response.json()
    assert not body['preference_state']['values'] and not calls
    assert body['conversation_agent']['tool_calls']==0 and len(packets)<=4
    with agent.factory()as session:
        cold=load_conversation_context(session,user_id=USER_ID,task_id=agent.task)
        assert not cold.preferences.values
        assert session.scalar(select(RentalWorkflowToolRun.id).where(
            RentalWorkflowToolRun.run_id==body['workflow_run_id'])) is None
    before=len(packets),len(agent.calls)
    replay=post(agent,message,message_id=mid)
    assert replay.status_code==200 and replay.json()['replayed']
    assert replay.json()['preference_state']==body['preference_state']
    assert before==(len(packets),len(agent.calls)) and not calls

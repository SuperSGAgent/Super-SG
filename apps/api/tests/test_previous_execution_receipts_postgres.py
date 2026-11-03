"""Cold original F2 provenance with the actual Responses encoder; MockTransport only."""
import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_current_destination_address_postgres import (
    test_original_model_proposal_uses_owned_literal_address_without_renaming_school_and_cold_replays as original_f2,
)
from test_rental_task_lifecycle_v2_postgres import events_for
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.config import settings
from api.llm import chatgpt_plan
from api.llm.runtime import AgentRuntime
from api.persistence.models import RentalWorkflowToolRun, UserTask
from api.routes import rental_chat
from api.services import conversation_tools

MESSAGE='你这轮使用的学校地点依据是什么？请区分我提供的地址、地点工具核对结果以及还没确认的内容，不要新搜房。'


@pytest.mark.parametrize('provider_building,scope', [
    ('CANADIAN INTERNATIONAL SCHOOL (LAKESIDE CAMPUS)', 'campus_and_address'),
    ('CANADIAN INTERNATIONAL SCHOOL', 'institution_and_address'),
])
def test_original_f2_factual_receipt_survives_cold_context_and_exact_responses_admission(agent, monkeypatch, provider_building, scope):  # noqa: F811
    original_f2(agent, monkeypatch, provider_building, scope)
    original_release=rental_chat.resolve_agent_release_plan
    def serving_release(*args, **kwargs):
        selected=original_release(*args, **kwargs)
        endpoint=replace(selected.served.primary, base_url=chatgpt_plan.ORIGIN, model='gpt-6.1-sol',
            membership_authorized=True, provider_type='openai', api_key=None, api_key_env=None)
        return replace(selected, served=replace(selected.served, primary=endpoint))
    monkeypatch.setattr(rental_chat,'resolve_agent_release_plan',serving_release)
    def no_provider():
        raise AssertionError('Factual previous execution context must not call provider or tools')
    monkeypatch.setattr(conversation_tools,'address_provider',no_provider)
    captured=[]
    runtime_packets=[]
    reply='地点工具此前已核对所提供的地址和学校，参考点为 7 Jurong West Street 41，邮编649414；这是公开参考点，不代表实际入口或已核实通勤。后台曾检索候选，不等于已展示或找到符合条件的房源。'
    if scope=='institution_and_address':
        reply+='校区标签来自用户陈述，地点服务未独立证明该标签。'
    output={'task_context':proposal('请区分我提供的地址、地点工具核对结果以及还没确认的内容','factual'),
        'reply':reply}
    def handler(request):
        captured.append(request.content)
        body={'status':'completed','model':'gpt-6.1-sol','output':[{'type':'message',
            'content':[{'type':'output_text','text':json.dumps(output,ensure_ascii=False)}]}],
            'usage':{'input_tokens':50,'output_tokens':23,'total_tokens':73}}
        return httpx.Response(200,text='data: '+json.dumps({'type':'response.completed','response':body})+'\n\n')
    client=httpx.Client
    monkeypatch.setattr(chatgpt_plan.httpx,'Client',lambda **kwargs:client(**kwargs,transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(chatgpt_plan,'_access_token',lambda timeout:'fixture-no-network')
    monkeypatch.setattr(settings,'CHATGPT_PLAN_LOCAL_ENABLED',True)
    monkeypatch.setattr(settings,'CHATGPT_PLAN_CREDENTIALS_FILE','fixture-not-read')
    monkeypatch.setattr(settings,'APP_ENV','test')
    class Runtime:
        def __init__(self,release):
            self.actual=AgentRuntime(release)
        def generate_structured(self,**kwargs):
            packet=json.loads(kwargs['messages'][0]['content'])
            runtime_packets.append(packet)
            receipt=packet['previous_execution_receipts']
            if root:=os.environ.get('RECEIPT_PACKET_EVIDENCE_DIR'):
                directory=Path(root);directory.mkdir(parents=True,exist_ok=True)
                (directory/'observer.private.json').write_text(json.dumps({'receipt':receipt},ensure_ascii=False,indent=2))
            assert receipt['timezone']=='Asia/Singapore'
            assert receipt['place']['valid_at_read'] is True
            assert all(receipt['place'][key].endswith('+08:00') for key in ('observed_at','read_at','expires_at'))
            assert len(json.dumps(receipt,ensure_ascii=False,separators=(',',':')).encode())<=900
            assert receipt['place']['identity_scope']==scope
            assert receipt['place']['user_address']=='7 Jurong West Street 41，邮编649414'
            assert receipt['place']['observed_at']<receipt['place']['read_at']<receipt['place']['expires_at']
            assert receipt['search']['returned_details']>0
            assert 'listing_id' not in json.dumps(receipt) and 'tool_run_id' not in json.dumps(receipt)
            agent.calls.append(kwargs)
            try:
                return self.actual.generate_structured(**kwargs)
            except Exception as error:
                if root:=os.environ.get('RECEIPT_PACKET_EVIDENCE_DIR'):
                    (Path(root)/'runtime-error.private.txt').write_text(type(error).__name__+': '+str(error))
                raise
    monkeypatch.setattr(rental_chat,'AgentRuntime',Runtime)
    with agent.factory() as session:
        task=session.get(UserTask,agent.task)
        revision=task.preference_revision
        before=task.preference_state['values']
    response=post(agent,MESSAGE,revision=revision)
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['tool_calls']==0
    assert body['conversation_agent']['model_calls']==1
    assert len(captured)==1 and len(runtime_packets)==1, {'body':body,'runtime_packets':runtime_packets}
    events=events_for(agent,body)
    admission=next(e.payload for e in events if e.event_type=='agent.model_input_admitted')
    assert admission['total_planned_bound']<=40000 and admission['token_limit']==40000
    assert admission['submitted_sha256']==hashlib.sha256(captured[0]).hexdigest()
    assert admission['submitted_bytes']==len(captured[0])
    payload=json.loads(captured[0])
    assert payload['input'][-1]=={'role':'user','content':MESSAGE}
    assert payload['text']['format']=={'type':'json_object'}
    from sqlalchemy import select
    with agent.factory() as session:
        assert session.get(UserTask,agent.task).preference_state['values']==before
        assert session.scalar(select(RentalWorkflowToolRun.id).where(RentalWorkflowToolRun.run_id==body['workflow_run_id'])) is None
    if root:=os.environ.get('RECEIPT_PACKET_EVIDENCE_DIR'):
        directory=Path(root)/scope;directory.mkdir(parents=True,exist_ok=False)
        (directory/'submitted.private.json').write_bytes(captured[0])
        (directory/'admission.json').write_text(json.dumps(admission,indent=2)+'\n')
        receipt=runtime_packets[0]['previous_execution_receipts']
        (directory/'readview.private.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')

"""Actual JSON-object compiler+MockTransport; no DB/provider or model execution."""
import hashlib
import json
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from test_task_correction_transport_integration import correction_tools
from test_task_purpose_v2_binding import proposal

from api.config import settings
from api.domain.conversation_agent import UpdatePreferences
from api.domain.rental_progressive import RentalWorkNode
from api.domain.rental_update_obligation import staged_current_targets
from api.llm import chatgpt_plan
from api.llm.contracts import ModelEndpoint
from api.llm.runtime import AgentRuntime
from api.services import rental_task_lifecycle as lifecycle
from api.services.conversation_context import ConversationContext


@pytest.mark.parametrize('lane,duplicate',[
    ('typed_proposal',False),('pending_requirements',False),('typed_proposal',True),
    ('task_context',False),('task_context',True),
])
def test_json_object_cycle_same_wire_admission_and_no_repeated_budget(monkeypatch,lane,duplicate):
    message='请帮我找两个房间。预算最多1400。我需要做饭。'
    tools=correction_tools(message)
    context=ConversationContext(preferences=tools.original)
    raw=proposal('请帮我找两个房间')
    if lane=='typed_proposal':
        raw['goals'].append({**raw['goals'][0],'kind':'journey','journey_detail':'duration'})
    first={'task_context':raw,'changes':{'budget_ceiling_sgd':1400,'cooking_required':False,
        'evidence_clauses':{'budget_ceiling_sgd':1,'cooking_required':2}}}
    corrected={'task_context':proposal('请帮我找两个房间'),
        'changes':{'cooking_required':True,'evidence_clauses':{'cooking_required':2}}}
    if lane == 'task_context':
        first['task_context'].update(control='pause', control_quote='请帮我找两个房间')
        first['changes']['cooking_required'] = True  # retained immutable candidate
        corrected.pop('changes')
    events=[];usage=[];executed=[];sent=[]
    run=SimpleNamespace(id=tools.task_state.run_id,deadline_at=datetime.now(UTC)+timedelta(seconds=40),tool_calls_used=0)
    workflows=SimpleNamespace(append_event=lambda r,name,payload:events.append((name,payload)),
        record_model_result=lambda r,**kw:usage.append(kw['usage']))
    monkeypatch.setattr(lifecycle,'owned_run',lambda *a:(workflows,run))
    monkeypatch.setattr(lifecycle,'link_committed_goals',lambda *a:None)
    def drain(**kwargs):
        results=[]
        for data in tools.task_state.proposed_actions:
            call=UpdatePreferences.model_validate(data)
            if data in executed:
                continue
            patch,profile,_,transition,notes=tools.prepare_preference_change(call)
            executed.append(data)
            tools.patch,tools.profile,tools.state,tools.notes=patch,profile,transition.state,notes
            targets=staged_current_targets(call,tools,'message')
            obligation=tools.task_state.update_obligation.accept(targets,source_message_id='message')
            tools.task_state=tools.task_state.model_copy(update={'update_obligation':obligation})
            tools.task_state=tools.task_state.observe_node(RentalWorkNode(node_id=str(len(executed)),
                tool='preferences.propose',parameters_sha256=lifecycle.digest(data),
                tool_run_id=str(len(executed)),source_id='source-'+str(len(executed)),status='succeeded'))
            run.tool_calls_used+=1
        pending=tools.task_state.update_obligation.unresolved if tools.task_state.update_obligation else ()
        blockers=('TASK.REQUIREMENT_PROPOSAL_UNRESOLVED',) if pending else ()
        tools.task_state=tools.task_state.set_execution_blockers(blockers)
        return results,lifecycle.RequiredTaskAction(blockers=blockers)
    monkeypatch.setattr(lifecycle,'drain_required_actions',drain)
    endpoint=ModelEndpoint('openai',chatgpt_plan.ORIGIN,'gpt-6.1-sol','',None,
        {'chatgpt_plan':True,'json_object':True,'json_schema':False},True)
    release=SimpleNamespace(primary=endpoint,fallback=None,policy={'allowed_roles':['rental_intake'],
        'max_output_tokens':800,'reasoning_effort':'low'},prompt=lambda role:'Preserve user facts and all provenance guards.')
    def handle(request):
        admitted=[p for name,p in events if name=='agent.model_input_admitted'][-1]
        assert hashlib.sha256(request.content).hexdigest()==admitted['submitted_sha256']
        assert len(request.content)==admitted['submitted_bytes']
        payload=json.loads(request.content)
        packet_text=next(item['content'] for item in payload['input'] if '"task_protocol"' in item['content'])
        packet=json.loads(packet_text.rsplit('\n\n',1)[-1])
        assert {'role':'user','content':message} in payload['input']
        sent.append(packet)
        value=first if len(sent)==1 else corrected
        assert len(sent)<=(3 if duplicate else 2)
        text=json.dumps(value,ensure_ascii=False)
        if duplicate and len(sent)==2:
            text=text[:-1]+',"task_context":'+json.dumps(corrected['task_context'],ensure_ascii=False)+'}'
        body={'status':'completed','model':'gpt-6.1-sol','usage':{
            'input_tokens':8000 if len(sent)==1 else 50,'output_tokens':104 if len(sent)==1 else 23,
            'total_tokens':8104 if len(sent)==1 else 73},
            'output':[{'type':'message','content':[{'type':'output_text','text':text}]}]}
        return httpx.Response(200,text='data: '+json.dumps({'type':'response.completed','response':body})+'\n\n')
    client=httpx.Client
    monkeypatch.setattr(chatgpt_plan.httpx,'Client',lambda **kw:client(**kw,transport=httpx.MockTransport(handle)))
    monkeypatch.setattr(chatgpt_plan,'_access_token',lambda timeout:'not-sent-to-network')
    monkeypatch.setattr(settings,'CHATGPT_PLAN_LOCAL_ENABLED',True)
    monkeypatch.setattr(settings,'APP_ENV','test')
    monkeypatch.setattr(settings,'CHATGPT_PLAN_CREDENTIALS_FILE','fixture-not-read')
    result=lifecycle.run_v2_cycle(tools=tools,context=context,
        session_factory=SimpleNamespace(begin=lambda:nullcontext(None)),runtime=AgentRuntime(release),
        release=release,native=False,user_id='owner',task_id=tools.task_id,message_id='message',message=message,
        run_id=run.id,lease_owner='fixture',permissions={'listing:search'},deadline=run.deadline_at,
        max_tools=4,max_calls=4,token_limit=40000)
    assert len(sent)==(3 if duplicate else 2) and sent[1]['task_correction']['lane']==lane
    if lane == 'task_context':
        admissions = [p for name, p in events if name == 'agent.model_input_admitted']
        assert admissions[1]['spent_actual'] == 8104
        assert admissions[1]['total_planned_bound'] + 8104 <= 40000
        assert set(sent[1]['response_schema']['properties']) == {'task_context'}
    assert 'task_correction' not in sent[0]  # first-call full capability unchanged
    assert [entry['total_tokens'] for entry in usage]==[8104,*([73]*(2 if duplicate else 1))]
    assert tools.task_state.total_tokens==(8250 if duplicate else 8177) and tools.task_state.model_calls==(3 if duplicate else 2)
    assert not tools.task_state.model_inflight
    assert len(executed)==(2 if lane=='pending_requirements' else 1)
    fields=[op['f'] for call in executed for op in call['operations']]
    assert fields.count('budget.max_monthly_sgd')==1 and fields.count('cooking.required')==1
    assert not tools.task_state.update_obligation.unresolved
    assert result[-1] is False

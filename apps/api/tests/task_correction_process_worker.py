"""Real isolated workflow/process cutpoints; no external tools or model."""
import json
import os
from types import SimpleNamespace
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.config import settings
from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
    ModelEndpoint,
)
from api.llm.diagnostics import validation_issues
from api.llm.releases import ResolvedAgentRelease
from api.services import rental_task_lifecycle as lifecycle
from api.services.conversation_tools import ConversationTools
from api.services.rental_preferences import RentalPreferenceService
from api.services.workflows import RentalWorkflowService


def main():
    data=json.loads(os.environ['TASK_CORRECTION_PROCESS_CASE'])
    settings.WORKFLOW_TIME_BUDGET_MS=40000
    settings.RENTAL_AGENT_MAX_MODEL_CALLS=4
    settings.RENTAL_AGENT_MAX_TOTAL_TOKENS=40000
    settings.RENTAL_AGENT_NATIVE_TOOLS_ENABLED=False
    engine=create_engine(os.environ['TEST_DATABASE_URL'],connect_args={
        'options':'-csearch_path='+data['schema'],'connect_timeout':2})
    factory=sessionmaker(bind=engine,expire_on_commit=False)
    owner,task,mid,message=data['owner'],UUID(data['task_id']),data['message_id'],data['message']
    goal={'version':'rental-task-context-v2','goals':[{'kind':'needs','actor':'current_user',
        'modality':'request','quote':'我想更新需求'}]}
    first={'task_context':json.loads(json.dumps(goal)),'changes':{'budget_ceiling_sgd':1400,
        'cooking_required':False,'evidence_clauses':{'budget_ceiling_sgd':1,'cooking_required':2}}}
    if data['case']!='cold_pending':
        first['task_context']['goals'].append({**goal['goals'][0],'kind':'journey','journey_detail':'duration'})
    corrected={'task_context':goal,'changes':{'cooking_required':True,'evidence_clauses':{'cooking_required':2}}}
    calls=[];admissions=[];executed=[]
    class Runtime:
        def __init__(self,release):
            pass
        def generate_structured(self,**kwargs):
            calls.append(kwargs['schema_name'])
            if data['mode']=='producer' and len(calls)==2 and data['case']=='inflight':
                os._exit(72)
            value=corrected
            if data['mode']=='producer':
                value=first if len(calls)==1 else corrected
            raw=json.dumps(value,ensure_ascii=False)
            if data['mode']=='producer' and len(calls)==2:
                raw=raw[:-1]+',"task_context":'+json.dumps(goal,ensure_ascii=False)+'}'
            generation=GenerationResult(raw,'scripted-correction-no-network',
                GenerationUsage(input_tokens=50,output_tokens=23,total_tokens=73))
            try:
                parsed=kwargs['response_model'].model_validate(value)
            except ValidationError as exc:
                raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
                    validation_issues=validation_issues(exc,kwargs['response_model']),generation=generation) from exc
            return SimpleNamespace(value=parsed,generation=generation)
    original_admission=lifecycle.model_input_admission
    def admission(*args,**kwargs):
        admissions.append(True)
        stop=3 if data['case']=='cold_pending' else 2
        if data['mode']=='producer' and data['case']!='inflight' and len(admissions)==stop:
            os._exit(74)
        return original_admission(*args,**kwargs)
    lifecycle.model_input_admission=admission
    original_execute=ConversationTools.execute
    def execute(self,call,**kwargs):
        executed.append(call.model_dump(mode='json'))
        if data['mode']=='resume' and data['case']=='inflight':
            raise AssertionError('Unknown model reservation must not execute')
        return original_execute(self,call,**kwargs)
    ConversationTools.execute=execute
    release=ResolvedAgentRelease(id=None,label='correction-cutpoint',protocol_version='test',
        primary=ModelEndpoint('openai','http://127.0.0.1:1','gpt-6.1-sol','',None),fallback=None,behavior={},
        policy={'conversation_task_context_version':'rental-task-context-v2','conversation_route_tool_enabled':True,
            'conversation_review_mode':'on_rejection','conversation_max_calls_per_turn':4},managed=False)
    with factory.begin() as session:
        prepared=RentalPreferenceService(session).prepare(user_id=owner,task_id=task,
            client_message_id=mid,base_revision=0,message=message)
        run=RentalWorkflowService(session).start(user_id=owner,task_id=task,client_message_id=mid,
            request_hash=prepared.request_hash,expected_preference_revision=0,release_id=None,
            max_tool_calls=4,time_budget_ms=40000,lease_owner=data['mode'],lease_seconds=60,exclusive_task_turn=True).run
        run_id=run.id
    result=lifecycle.run_task_turn(session_factory=factory,runtime_class=Runtime,release=release,
        prepared=prepared,user_id=owner,task_id=task,message_id=mid,message=message,run_id=run_id,
        lease_owner=data['mode'],permissions={'listing:search'})
    print(json.dumps({'response':result,'model_calls_in_process':len(calls),
        'executed_actions':executed},ensure_ascii=False,default=str))
    engine.dispose()


if __name__=='__main__':
    main()

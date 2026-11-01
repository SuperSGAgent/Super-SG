"""Actual reset tool-result crash/restore cutpoint, never external I/O."""
import json
import os
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.config import settings
from api.llm.contracts import GenerationResult, GenerationUsage, ModelEndpoint
from api.llm.releases import ResolvedAgentRelease
from api.services import rental_task_lifecycle as lifecycle
from api.services.conversation_tools import ConversationTools
from api.services.rental_preferences import RentalPreferenceService
from api.services.workflows import RentalWorkflowService


def main():
    data = json.loads(os.environ['RESET_RESTORE_PROCESS_CASE'])
    settings.WORKFLOW_TIME_BUDGET_MS = 40000
    settings.RENTAL_AGENT_MAX_MODEL_CALLS = 4
    settings.RENTAL_AGENT_MAX_TOTAL_TOKENS = 40000
    settings.RENTAL_AGENT_NATIVE_TOOLS_ENABLED = False
    engine = create_engine(os.environ['TEST_DATABASE_URL'], connect_args={
        'options': '-csearch_path=' + data['schema'], 'connect_timeout': 2})
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    task_id, owner, mid, message = UUID(data['task_id']), data['owner'], data['message_id'], data['message']
    calls = []
    class Runtime:
        def __init__(self, release):
            pass
        def generate_structured(self, **kwargs):
            assert data['mode']=='crash_result', 'Restoration must not ask another model'
            calls.append(kwargs['schema_name'])
            value = {'task_context': {'version': 'rental-task-context-v2', 'control':'resume','control_quote':'重新开始找房', 'goals': [{
                'kind':'needs','actor':'current_user','modality':'request','quote':'重新开始找房'}]},
                'changes': {'reset_search':True,'reset_context_clause':0,'profile':'professional',
                    'budget_ceiling_sgd':1400,'evidence_clauses':{'profile':1,'budget_ceiling_sgd':2}}}
            if data.get('sequence'):
                value['changes']={'reset_search':True,'reset_context_clause':0}
            return SimpleNamespace(value=kwargs['response_model'].model_validate(value),
                generation=GenerationResult(json.dumps(value,ensure_ascii=False),'scripted-reset-no-network',
                    GenerationUsage(input_tokens=50,output_tokens=23,total_tokens=73)))
    if data['mode']=='crash_result':
        original=lifecycle.execute_node
        def execute(**kwargs):
            original(**kwargs)
            if data.get('sequence'):
                from api.domain.rental_need_changes import RentalNeedChanges
                tools=kwargs['tools']
                action=RentalNeedChanges(profile='professional',budget_ceiling_sgd=1400,
                    evidence_clauses={'profile':1,'budget_ceiling_sgd':2}).to_action(
                        message,prior_state=tools.state,**tools.current_renter_actor_binding())
                tools.task_state=lifecycle.observe_action_proposals(tools.task_state,(action,))
                original(**{**kwargs,'call':action})
            os._exit(73)
        lifecycle.execute_node=execute
    else:
        def forbidden(*args,**kwargs):
            raise AssertionError('Committed reset must not execute again')
        ConversationTools.execute=forbidden
    release=ResolvedAgentRelease(id=None,label='reset-cutpoint',protocol_version='test',
        primary=ModelEndpoint('openai','http://127.0.0.1:1','gpt-6.1-sol','',None),fallback=None,
        behavior={},policy={'conversation_task_context_version':'rental-task-context-v2',
            'conversation_review_mode':'on_rejection','conversation_max_calls_per_turn':4},managed=False)
    with factory.begin() as session:
        prepared=RentalPreferenceService(session).prepare(user_id=owner,task_id=task_id,
            client_message_id=mid,base_revision=data['base_revision'],message=message)
        run=RentalWorkflowService(session).start(user_id=owner,task_id=task_id,
            client_message_id=mid,request_hash=prepared.request_hash,expected_preference_revision=data['base_revision'],
            release_id=None,max_tool_calls=4,time_budget_ms=40000,lease_owner=data['mode'],
            lease_seconds=60,exclusive_task_turn=True).run
        run_id=run.id
    result=lifecycle.run_task_turn(session_factory=factory,runtime_class=Runtime,release=release,
        prepared=prepared,user_id=owner,task_id=task_id,message_id=mid,message=message,run_id=run_id,
        lease_owner=data['mode'],permissions={'listing:search'})
    print(json.dumps({'response':result,'model_calls_in_process':len(calls)},ensure_ascii=False,default=str))
    engine.dispose()


if __name__=='__main__':
    main()

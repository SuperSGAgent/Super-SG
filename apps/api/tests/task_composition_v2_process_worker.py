"""Fresh-process cutpoints: same checkpoint control/pending goal/token state."""
import json
import os
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.config import settings
from api.llm.contracts import GenerationResult, GenerationUsage, ModelEndpoint
from api.llm.releases import ResolvedAgentRelease
from api.services import rental_completion
from api.services.conversation_tools import ConversationTools
from api.services.rental_preferences import RentalPreferenceService
from api.services.rental_task_lifecycle import run_task_turn
from api.services.workflows import RentalWorkflowService


def main():
    data=json.loads(os.environ['TASK_COMPOSITION_PROCESS_CASE'])
    settings.RENTAL_AGENT_NATIVE_TOOLS_ENABLED=False
    settings.RENTAL_AGENT_MAX_MODEL_CALLS=4
    settings.RENTAL_AGENT_MAX_TOTAL_TOKENS=40000
    engine=create_engine(os.environ['TEST_DATABASE_URL'],connect_args={'options':'-csearch_path='+data['schema'],'connect_timeout':2})
    factory=sessionmaker(bind=engine,expire_on_commit=False)
    owner,task=data['owner'],UUID(data['task_id'])
    message,mid=data['message'],data['message_id']
    calls=[]
    class Runtime:
        def __init__(self,release):
            pass
        def generate_structured(self,**kwargs):
            assert data['mode'].startswith('crash'),'Committed/unknown understanding was re-issued'
            calls.append(kwargs['schema_name'])
            if data['cut']=='model':
                os._exit(75)
            value={'task_context':{'version':'rental-task-context-v2','control':'pause','control_quote':'暂停新搜索和路线',
                'goals':[{'kind':'contact_preparation','actor':'current_user','modality':'request','quote':'给我三个联系前的问题'},
                         {'kind':'explanation','actor':'current_user','modality':'request','quote':'说明刚才两套广告缺口','listing_ids':[data['missing_id']]}]},'reply':''}
            return SimpleNamespace(value=kwargs['response_model'].model_validate(value),
                generation=GenerationResult(content=json.dumps(value,ensure_ascii=False),model='no-network',usage=GenerationUsage(total_tokens=73)))
    if data['mode'].startswith('crash') and data['cut']=='contact':
        rental_completion.finalize_task_turn=lambda *args,**kwargs:os._exit(76)
    def no_io(*args,**kwargs):
        raise AssertionError('Non-authorizing pending source triggered tool I/O')
    ConversationTools.execute=no_io
    release=ResolvedAgentRelease(id=None,label='isolated-composition',protocol_version='test',
        primary=ModelEndpoint(provider_type='openai',base_url='http://127.0.0.1:1',model='no-network',api_key='',api_key_env=None,
            capabilities={'json_object':True,'json_schema':False}),fallback=None,behavior={},
        policy={'conversation_task_context_version':'rental-task-context-v2','conversation_review_mode':'on_rejection','conversation_max_calls_per_turn':4},managed=False)
    with factory.begin()as session:
        prepared=RentalPreferenceService(session).prepare(user_id=owner,task_id=task,client_message_id=mid,base_revision=0,message=message)
        started=RentalWorkflowService(session).start(user_id=owner,task_id=task,client_message_id=mid,request_hash=prepared.request_hash,
            expected_preference_revision=0,release_id=None,max_tool_calls=4,time_budget_ms=40000,
            lease_owner=data['mode'],lease_seconds=60,exclusive_task_turn=True)
        run=started.run.id
    result=run_task_turn(session_factory=factory,runtime_class=Runtime,release=release,prepared=prepared,
        user_id=owner,task_id=task,message_id=mid,message=message,run_id=run,lease_owner=data['mode'],permissions={'listing:search'})
    print(json.dumps({'response':result,'model_calls_in_process':len(calls)},ensure_ascii=False,default=str))
    engine.dispose()


if __name__=='__main__':
    main()

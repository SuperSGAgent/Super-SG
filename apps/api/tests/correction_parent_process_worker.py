"""Owned B15 crash cutpoint after sibling commit; no provider/model network."""
import json
import os
from types import SimpleNamespace
from uuid import UUID

from rental_chat_test_support import USER_ID
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from test_correction_parent_rejection_postgres import MESSAGE, original_proposal

from api.config import settings
from api.llm.contracts import GenerationResult, GenerationUsage, ModelEndpoint
from api.llm.releases import ResolvedAgentRelease
from api.services import rental_task_lifecycle as lifecycle
from api.services.conversation_tools import ConversationTools
from api.services.rental_preferences import RentalPreferenceService
from api.services.workflows import RentalWorkflowService


def main():
    data = json.loads(os.environ['CORRECTION_PARENT_PROCESS_CASE'])
    settings.WORKFLOW_TIME_BUDGET_MS = 40000
    settings.RENTAL_AGENT_MAX_MODEL_CALLS = 4
    settings.RENTAL_AGENT_MAX_TOTAL_TOKENS = 40000
    settings.RENTAL_AGENT_NATIVE_TOOLS_ENABLED = False
    engine = create_engine(os.environ['TEST_DATABASE_URL'], connect_args={
        'options': '-csearch_path=' + data['schema'], 'connect_timeout': 2})
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    task, mid = UUID(data['task_id']), data['message_id']
    calls, executed, admissions = [], [], []

    class Runtime:
        def __init__(self, release):
            pass

        def generate_structured(self, **kwargs):
            calls.append(kwargs['schema_name'])
            assert data['mode'] == 'producer' and len(calls) == 1
            value = original_proposal()
            return SimpleNamespace(value=kwargs['response_model'].model_validate(value),
                generation=GenerationResult(json.dumps(value, ensure_ascii=False), 'scripted-no-network',
                    GenerationUsage(input_tokens=50, output_tokens=23, total_tokens=73)))

    original_admission = lifecycle.model_input_admission

    def admission(*args, **kwargs):
        admissions.append(True)
        if data['mode'] == 'producer' and len(admissions) == 2:
            os._exit(77)
        result = original_admission(*args, **kwargs)
        return {**result, 'admitted': False} if data['mode'] == 'resume' else result

    lifecycle.model_input_admission = admission
    original_execute = ConversationTools.execute

    def execute(self, call, **kwargs):
        executed.append(call.model_dump(mode='json'))
        assert data['mode'] == 'producer' and call.tool == 'preferences.propose'
        return original_execute(self, call, **kwargs)

    ConversationTools.execute = execute
    release = ResolvedAgentRelease(id=None, label='parent-cutpoint', protocol_version='test',
        primary=ModelEndpoint('openai', 'http://127.0.0.1:1', 'gpt-6.1-sol', '', None),
        fallback=None, behavior={}, policy={'conversation_task_context_version': 'rental-task-context-v2',
            'conversation_route_tool_enabled': True, 'conversation_review_mode': 'on_rejection',
            'conversation_max_calls_per_turn': 4}, managed=False)
    with factory.begin() as session:
        prepared = RentalPreferenceService(session).prepare(user_id=USER_ID, task_id=task,
            client_message_id=mid, base_revision=data['revision'], message=MESSAGE)
        run = RentalWorkflowService(session).start(user_id=USER_ID, task_id=task, client_message_id=mid,
            request_hash=prepared.request_hash, expected_preference_revision=data['revision'], release_id=None,
            max_tool_calls=4, time_budget_ms=40000, lease_owner=data['mode'], lease_seconds=60,
            exclusive_task_turn=True).run
        run_id = run.id
    result = lifecycle.run_task_turn(session_factory=factory, runtime_class=Runtime, release=release,
        prepared=prepared, user_id=USER_ID, task_id=task, message_id=mid, message=MESSAGE,
        run_id=run_id, lease_owner=data['mode'], permissions={'listing:search'})
    print(json.dumps({'response': result, 'model_calls_in_process': len(calls),
        'executed_actions': executed}, ensure_ascii=False, default=str))
    engine.dispose()


if __name__ == '__main__':
    main()

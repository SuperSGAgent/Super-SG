"""Actual abrupt v2 process cut after reservation/result; no network."""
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
    data = json.loads(os.environ['RENTAL_TASK_PROCESS_CASE'])
    settings.WORKFLOW_TIME_BUDGET_MS = 40000
    settings.RENTAL_AGENT_MAX_MODEL_CALLS = 4
    settings.RENTAL_AGENT_MAX_TOTAL_TOKENS = 40000
    settings.RENTAL_AGENT_NATIVE_TOOLS_ENABLED = False
    engine = create_engine(os.environ['TEST_DATABASE_URL'], connect_args={
        'options': '-csearch_path=' + data['schema'], 'connect_timeout': 2})
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    owner, task_id = data['owner'], UUID(data['task_id'])
    message, mid = data['message'], data['message_id']
    actions = []
    class Runtime:
        def __init__(self, release):
            pass
        def generate_structured(self, **kwargs):
            assert data['mode'].startswith('crash'), 'Restored needs must not require another model'
            actions.append(kwargs['schema_name'])
            value = {'task_context': {'version': 'rental-task-context-v2', 'goals': [{
                'kind': 'needs', 'actor': 'current_user', 'modality': 'request', 'quote': '一个人住'}]},
                'changes': {'occupants': 1}, 'reply': ''}
            return SimpleNamespace(value=kwargs['response_model'].model_validate(value),
                generation=GenerationResult(content=json.dumps(value), model='scripted-no-network',
                    usage=GenerationUsage(input_tokens=50, output_tokens=23, total_tokens=73)))
    original = lifecycle.execute_node
    if data['mode'] == 'crash_result':
        def execute(**kwargs):
            original(**kwargs)
            os._exit(73)
        lifecycle.execute_node = execute
    elif data['mode'] == 'crash_reserved':
        ConversationTools.execute = lambda *args, **kwargs: os._exit(74)
    else:
        def forbidden(*args, **kwargs):
            raise AssertionError('Committed or uncertain tool re-executed')
        ConversationTools.execute = forbidden
    release = ResolvedAgentRelease(id=None, label='isolated-v2', protocol_version='test',
        primary=ModelEndpoint(provider_type='openai', base_url='http://127.0.0.1:1',
            model='scripted-no-network', api_key='', api_key_env=None), fallback=None,
        behavior={}, policy={'conversation_task_context_version': 'rental-task-context-v2',
            'conversation_review_mode': 'on_rejection', 'conversation_max_calls_per_turn': 4}, managed=False)
    with factory.begin() as session:
        prepared = RentalPreferenceService(session).prepare(user_id=owner, task_id=task_id,
            client_message_id=mid, base_revision=0, message=message)
        started = RentalWorkflowService(session).start(user_id=owner, task_id=task_id,
            client_message_id=mid, request_hash=prepared.request_hash,
            expected_preference_revision=0, release_id=None, max_tool_calls=4,
            time_budget_ms=40000, lease_owner=data['mode'], lease_seconds=60, exclusive_task_turn=True)
        run_id = started.run.id
    result = lifecycle.run_task_turn(session_factory=factory, runtime_class=Runtime, release=release,
        prepared=prepared, user_id=owner, task_id=task_id, message_id=mid, message=message,
        run_id=run_id, lease_owner=data['mode'], permissions={'listing:search'})
    print(json.dumps({'response': result, 'model_invocations_in_process': len(actions)}, default=str))
    engine.dispose()


if __name__ == '__main__':
    main()

"""Real isolated crash after pending-goal reservation; never an external call."""
import json
import os
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.llm.contracts import GenerationResult, GenerationUsage, ModelEndpoint
from api.llm.releases import ResolvedAgentRelease
from api.services.conversation_tools import ConversationTools
from api.services.rental_preferences import RentalPreferenceService
from api.services.rental_task_lifecycle import run_task_turn
from api.services.workflows import RentalWorkflowService


def main():
    case = json.loads(os.environ['PENDING_GOAL_PROCESS_CASE'])
    engine = create_engine(os.environ['TEST_DATABASE_URL'], connect_args={
        'options': '-csearch_path=' + case['schema'], 'connect_timeout': 2})
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    owner, task_id = case['owner'], UUID(case['task_id'])
    with factory.begin() as session:
        prepared = RentalPreferenceService(session).prepare(user_id=owner, task_id=task_id,
            client_message_id=case['mid'], base_revision=case['revision'], message=case['message'])
        run = RentalWorkflowService(session).start(user_id=owner, task_id=task_id,
            client_message_id=case['mid'], request_hash=prepared.request_hash,
            expected_preference_revision=case['revision'], release_id=None, max_tool_calls=4,
            time_budget_ms=40000, lease_owner=case['mode'], lease_seconds=60).run
        run_id = run.id
    release = ResolvedAgentRelease(id=None, label='pending-isolated', protocol_version='test',
        primary=ModelEndpoint(provider_type='openai', base_url='http://127.0.0.1:1',
            model='scripted-no-network', api_key='', api_key_env=None), fallback=None,
        behavior={}, policy={'conversation_task_context_version': 'rental-task-context-v2'}, managed=False)
    calls = []
    class Runtime:
        def __init__(self, release):
            pass
        def generate_structured(self, **kwargs):
            calls.append(kwargs['schema_name'])
            if case['mode'] != 'crash':
                raise AssertionError('A pending-goal recovery called the model again')
            value = {'task_context': {'version': 'rental-task-context-v2', 'goals': [{
                'kind': 'needs', 'actor': 'current_user', 'modality': 'statement', 'quote': case['message']}]},
                'changes': {'occupants': 1, 'budget_ceiling_sgd': 1600}, 'reply': ''}
            return SimpleNamespace(value=kwargs['response_model'].model_validate(value),
                generation=GenerationResult(content=json.dumps(value, ensure_ascii=False),
                    model='scripted-no-network', usage=GenerationUsage(input_tokens=50, output_tokens=23, total_tokens=73)))
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        if call.tool == 'listings.search':
            if case['mode'] == 'crash':
                os._exit(75)
            raise AssertionError('In-doubt pending search was repeated')
        return original(self, call, **kwargs)
    ConversationTools.execute = execute
    response = run_task_turn(session_factory=factory, runtime_class=Runtime, release=release,
        prepared=prepared, user_id=owner, task_id=task_id, message_id=case['mid'],
        message=case['message'], run_id=run_id, lease_owner=case['mode'], permissions={'listing:search'})
    print(json.dumps({'response': response, 'process_model_calls': len(calls)}, default=str))


if __name__ == '__main__':
    main()

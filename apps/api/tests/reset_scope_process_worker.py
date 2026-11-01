"""Local actual process cut after committed reset sequence; never providers."""
import json
import os
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.config import settings
from api.domain.conversation_agent import UpdatePreferences
from api.llm.contracts import GenerationResult, GenerationUsage, ModelEndpoint
from api.llm.releases import ResolvedAgentRelease
from api.services import rental_task_lifecycle as lifecycle
from api.services.conversation_tools import ConversationTools
from api.services.rental_preferences import RentalPreferenceService
from api.services.workflows import RentalWorkflowService


def main():
    case = json.loads(os.environ['RESET_SCOPE_CASE'])
    settings.RENTAL_AGENT_MAX_MODEL_CALLS = 4
    settings.RENTAL_AGENT_MAX_TOTAL_TOKENS = 40000
    settings.RENTAL_AGENT_NATIVE_TOOLS_ENABLED = False
    engine = create_engine(os.environ['TEST_DATABASE_URL'], connect_args={
        'options': '-csearch_path=' + case['schema'], 'connect_timeout': 2})
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    owner, task = case['owner'], UUID(case['task_id'])
    calls = []
    class Runtime:
        def __init__(self, release):
            pass
        def generate_structured(self, **kwargs):
            assert case['mode'] == 'crash', 'No model redispatch on restore'
            calls.append(kwargs['schema_name'])
            value = {'task_context': {'version': 'rental-task-context-v2', 'control': 'resume', 'control_quote': '重新开始找房', 'control_occurrence': 0, 'goals': [{
                'kind': 'needs', 'actor': 'current_user', 'modality': 'request', 'quote': '重新开始找房', 'occurrence': 0}]},
                'changes': {'reset_search': True, 'reset_context_clause': 0}, 'reply': ''}
            return SimpleNamespace(value=kwargs['response_model'].model_validate(value),
                generation=GenerationResult(json.dumps(value, ensure_ascii=False), 'scripted-no-network',
                    GenerationUsage(input_tokens=50, output_tokens=23, total_tokens=73)))
    if case['mode'] == 'crash':
        execute = lifecycle.execute_node
        def interrupted(**kwargs):
            first = kwargs['call']
            if case['sequence'] == 'mixed':
                first = first.model_copy(update={'operations': UpdatePreferences(tool='preferences.propose', operations=[
                    {'o': 'remove', 'f': 'private_bathroom.required', 'q': '取消独卫要求'}]).operations})
            if case['sequence'] == 'mixed':
                tools = kwargs['tools']
                tools.task_state = tools.task_state.model_copy(update={'proposed_actions': tuple(
                    first.model_dump(mode='json') if action == kwargs['call'].model_dump(mode='json') else action
                    for action in tools.task_state.proposed_actions)})
                tools.task_state = lifecycle.observe_action_proposals(tools.task_state, (first,))
            try:
                execute(**{**kwargs, 'call': first})
            except Exception:
                import traceback
                traceback.print_exc()
                raise
            if case['sequence'] == 'repeated':
                for action in (
                    UpdatePreferences(tool='preferences.propose', operations=[
                        {'f': 'amenities', 'v': 'aircon', 's': 'hard', 'q': '必须有冷气'}]),
                    UpdatePreferences(tool='preferences.propose', reset_search=True, reset_quote='再重新开始找房'),
                    UpdatePreferences(tool='preferences.propose', operations=[
                        {'f': 'budget.max_monthly_sgd', 'v': 1400, 's': 'hard', 'q': '预算最多1400'}]),
                ):
                    kwargs['tools'].task_state = lifecycle.observe_action_proposals(kwargs['tools'].task_state, (action,))
                    try:
                        execute(**{**kwargs, 'call': action})
                    except Exception:
                        import traceback
                        traceback.print_exc()
                        raise
            os._exit(76)
        lifecycle.execute_node = interrupted
    else:
        def forbidden(*a, **k):
            raise AssertionError('No tool redispatch on restore')
        ConversationTools.execute = forbidden
    release = ResolvedAgentRelease(id=None, label='reset-scope', protocol_version='test',
        primary=ModelEndpoint('openai', 'http://127.0.0.1:1', 'scripted', '', None), fallback=None,
        behavior={}, policy={'conversation_task_context_version': 'rental-task-context-v2'}, managed=False)
    with factory.begin() as session:
        prepared = RentalPreferenceService(session).prepare(user_id=owner, task_id=task,
            client_message_id=case['mid'], base_revision=0, message=case['message'])
        run = RentalWorkflowService(session).start(user_id=owner, task_id=task,
            client_message_id=case['mid'], request_hash=prepared.request_hash,
            expected_preference_revision=0, release_id=None, max_tool_calls=4,
            time_budget_ms=40000, lease_owner=case['mode'], lease_seconds=60).run
        run_id = run.id
    result = lifecycle.run_task_turn(session_factory=factory, runtime_class=Runtime, release=release,
        prepared=prepared, user_id=owner, task_id=task, message_id=case['mid'], message=case['message'],
        run_id=run_id, lease_owner=case['mode'], permissions={'listing:search'})
    print(json.dumps({'response': result, 'model_calls': len(calls)}, ensure_ascii=False, default=str))


if __name__ == '__main__':
    main()

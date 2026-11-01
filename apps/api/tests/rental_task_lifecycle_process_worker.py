"""Subprocess fault harness. Only isolated test DB + scripted model, no provider."""
import json
import os
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.config import settings
from api.domain.conversation_agent import FinalAnswer
from api.llm.contracts import GenerationResult, GenerationUsage, ModelEndpoint
from api.llm.releases import ResolvedAgentRelease
from api.services.conversation_tools import ConversationTools
from api.services.rental_preferences import RentalPreferenceService
from api.services.rental_task_lifecycle import run_task_turn
from api.services.workflows import RentalWorkflowService


def main():
    data = json.loads(os.environ['RENTAL_TASK_PROCESS_CASE'])
    engine = create_engine(os.environ['TEST_DATABASE_URL'], connect_args={
        'options': '-csearch_path=' + data['schema'], 'connect_timeout': 2})
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    settings.RENTAL_AGENT_NATIVE_TOOLS_ENABLED = False
    owner, task_id, message, mid = data['owner'], UUID(data['task_id']), data['message'], data['message_id']
    purpose = {'version': 'rental-task-context-v1', 'goals': [{
        'kind': 'needs', 'actor': 'current_user', 'modality': 'request',
        'quote': message, 'span': [0, len(message)]}],
        'control': 'pause', 'control_quote': message, 'control_span': [0, len(message)]}
    if data.get('private_search'):
        purpose = {'version': 'rental-task-context-v1', 'goals': [{
            'kind': 'personal_comparison', 'actor': 'current_user', 'modality': 'request',
            'quote': message, 'span': [0, len(message)]}]}
        from test_advisor_ranking import inventory
        from test_rental_advice_delivery import fixture

        from api.domain.rental_decision import decision_evidence
        from api.services import conversation_tools
        original_execute = ConversationTools.execute
        def local_search(session, request, **kwargs):
            _, row, _ = fixture(quote='普通房，单人900/月。', offer_quote='单人900/月', amount=900)
            from api.services.search import _projection_metadata
            projection = _projection_metadata(session)
            context = kwargs['assessment_context']
            decision = decision_evidence(row, context.state, reports=context.reports,
                owner_id=owner, task_id=str(task_id), catalog_revision=projection.catalog_revision,
                context_epoch=context.context_epoch)
            row = row.model_copy(update={'candidate_assessment': decision})
            return inventory(row).model_copy(update={'projection': projection})
        conversation_tools.search_listings = local_search
        conversation_tools.resolve_owned_locality = lambda *args, **kwargs: None
        conversation_tools.rank_search_result = lambda state, result, **kwargs: result
        def search_only(self, call, **kwargs):
            assert call.tool == 'listings.search'
            return original_execute(self, call, **kwargs)
        ConversationTools.execute = search_only
    calls = []
    class Runtime:
        def __init__(self, release):
            pass

        def generate_structured(self, **kwargs):
            calls.append(kwargs['schema_name'])
            if data['mode'] == 'crash' and len(calls) == 2:
                # Real process termination AFTER the committed result TX, not
                # an exception converted by the HTTP route into terminal failure.
                os._exit(73)
            action = ({'action': 'tools', 'task_context': purpose,
                'calls': [{'tool': 'preferences.propose', 'budget_ceiling_sgd': 1200,
                    'evidence_clauses': {'budget_ceiling_sgd': 0}}]}
                if data['mode'] in {'crash', 'crash_reserved'} or data['mode'] == 'resume_reserved' and len(calls) == 1
                else {'action': 'answer', 'reply': 'Requirements retained.'})
            if data.get('private_search') and action.get('action') == 'tools':
                action = {'action': 'tools', 'task_context': purpose,
                    'calls': [{'tool': 'listings.search'}]}
            if issubclass(kwargs['response_model'], FinalAnswer):
                action.pop('action', None)
            return SimpleNamespace(value=kwargs['response_model'].model_validate(action),
                generation=GenerationResult(content='{}', model='scripted-no-network',
                    usage=GenerationUsage(input_tokens=10, output_tokens=10, total_tokens=20)))
    if data['mode'] == 'crash_reserved':
        def crash_reserved(*args, **kwargs):
            os._exit(74)
        ConversationTools.execute = crash_reserved
    elif data['mode'] != 'crash':
        def forbidden(*args, **kwargs):
            raise AssertionError('Committed result was re-executed after restart')
        ConversationTools.execute = forbidden
    release = ResolvedAgentRelease(id=None, label='isolated-test', protocol_version='test',
        primary=ModelEndpoint(provider_type='openai', base_url='http://127.0.0.1:1',
            model='scripted-no-network', api_key='', api_key_env=None), fallback=None,
        behavior={}, policy={'conversation_task_context_version': 'rental-task-context-v1',
            'conversation_review_mode': 'on_rejection', 'conversation_max_calls_per_turn': 4}, managed=False)
    with factory.begin() as session:
        prepared = RentalPreferenceService(session).prepare(user_id=owner, task_id=task_id,
            client_message_id=mid, base_revision=0, message=message)
        started = RentalWorkflowService(session).start(user_id=owner, task_id=task_id,
            client_message_id=mid, request_hash=prepared.request_hash,
            expected_preference_revision=0, release_id=None, max_tool_calls=4,
            time_budget_ms=settings.WORKFLOW_TIME_BUDGET_MS, lease_owner=data['mode'], lease_seconds=60,
            exclusive_task_turn=True)
        run_id = started.run.id
    result = run_task_turn(session_factory=factory, runtime_class=Runtime, release=release,
        prepared=prepared, user_id=owner, task_id=task_id, message_id=mid, message=message,
        run_id=run_id, lease_owner=data['mode'], permissions={'listing:search'})
    print(json.dumps({'response': result, 'model_invocations_in_process': len(calls)}, default=str))
    engine.dispose()


if __name__ == '__main__':
    main()

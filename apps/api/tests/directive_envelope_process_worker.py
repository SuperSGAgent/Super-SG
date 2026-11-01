"""Isolated PostgreSQL crash before model entry, and fresh process control read."""
import json
import os
from dataclasses import replace
from uuid import UUID

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.llm.contracts import ModelEndpoint
from api.llm.releases import ResolvedAgentRelease
from api.services.conversation_context import load_conversation_context
from api.services.rental_preferences import RentalPreferenceService
from api.services.rental_task_lifecycle import run_task_turn
from api.services.workflows import RentalWorkflowService


def main():
    case = json.loads(os.environ['EARLY_STOP_PROCESS_CASE'])
    if case.get('full_quote'):
        from api.domain import rental_followthrough
        original = rental_followthrough.affirmative_pause_clauses
        def full_literal_candidate(message, **kwargs):
            if message == case['message']:
                yield case['full_quote'], case['full_start']
            else:
                yield from original(message, **kwargs)
        # Candidate selection only. Actual accept_control revalidates the full
        # original envelope and ownership; no semantic proof is mocked.
        rental_followthrough.affirmative_pause_clauses = full_literal_candidate
    engine = create_engine(os.environ['TEST_DATABASE_URL'], connect_args={
        'options': '-csearch_path=' + case['schema'], 'connect_timeout': 2})
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    owner, task_id = case['owner'], UUID(case['task_id'])
    if case['mode'] == 'load':
        with factory() as session:
            result = load_conversation_context(session, user_id=owner, task_id=task_id)
            print(json.dumps({'paused': result.search_paused, 'epoch': result.epoch_start_turn}))
        return
    with factory.begin() as session:
        prepared = RentalPreferenceService(session).prepare(user_id=owner, task_id=task_id,
            client_message_id=case['mid'], base_revision=0, message=case['message'])
        run = RentalWorkflowService(session).start(user_id=owner, task_id=task_id,
            client_message_id=case['mid'], request_hash=prepared.request_hash,
            expected_preference_revision=0, release_id=None, max_tool_calls=4,
            time_budget_ms=40000, lease_owner='stop-process', lease_seconds=60).run
        run_id = run.id
    release = ResolvedAgentRelease(id=None, label='isolated-stop', protocol_version='test',
        primary=ModelEndpoint(provider_type='openai', base_url='http://127.0.0.1:1',
            model='no-provider', api_key='', api_key_env=None), fallback=None, behavior={},
        policy={'conversation_task_context_version': 'rental-task-context-v2'}, managed=False)
    class CrashBeforeModel:
        def __init__(self, release):
            if case['mode'] == 'crash':
                os._exit(73)

        def generate_structured(self, **kwargs):
            if case['mode'] == 'crash_reserved':
                os._exit(74)
            raise AssertionError('Unknown model reservation was redispatched')
    result = run_task_turn(session_factory=factory, runtime_class=CrashBeforeModel,
        release=replace(release, fallback=None), prepared=prepared, user_id=owner,
        task_id=task_id, message_id=case['mid'], message=case['message'],
        run_id=run_id, lease_owner='stop-process', permissions={'listing:search'})
    if case['mode'] != 'resume_reserved':
        raise AssertionError('Expected real abrupt process exit')
    print(json.dumps({'response': result}, default=str))


if __name__ == '__main__':
    main()

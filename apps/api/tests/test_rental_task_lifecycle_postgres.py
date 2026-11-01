"""Real committed checkpoints survive abrupt fresh-process termination."""
import json
import os
import subprocess
import sys
import traceback
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from test_conversation_agent_postgres import postgres_engine  # noqa: F401
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.domain.conversation_agent import FinalAnswer
from api.domain.preferences import PreferenceState
from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.persistence.models import (
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
    UserTask,
)
from api.routes import rental_chat


def qualified_runtime(client, monkeypatch, *, review_mode='on_rejection'):
    from api.services import conversation_transport
    monkeypatch.setattr(conversation_transport, 'native_enabled', lambda release: False)
    client.tracebacks = []
    original_error = rental_chat.logger.error
    def record_error(*args, **kwargs):
        client.tracebacks.append(traceback.format_exc())
        return original_error(*args, **kwargs)
    monkeypatch.setattr(rental_chat.logger, 'error', record_error)
    original = rental_chat.resolve_agent_release_plan
    def resolve(*args, **kwargs):
        selected = original(*args, **kwargs)
        return replace(selected, served=replace(selected.served, policy={**selected.served.policy,
            'conversation_task_context_version': 'rental-task-context-v1',
            'conversation_review_mode': review_mode}))
    monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', resolve)
    class Runtime:
        def __init__(self, release):
            pass

        def generate_structured(self, **kwargs):
            client.calls.append(kwargs)
            action = client.actions.pop(0)
            if isinstance(action, Exception):
                raise action
            if issubclass(kwargs['response_model'], FinalAnswer):
                action = {key: value for key, value in action.items() if key != 'action'}
            return SimpleNamespace(value=kwargs['response_model'].model_validate(action),
                generation=GenerationResult(content='{}', model='scripted-no-network',
                    usage=GenerationUsage(input_tokens=10, output_tokens=10, total_tokens=20)))
    monkeypatch.setattr(rental_chat, 'AgentRuntime', Runtime)


@pytest.mark.parametrize('invalid', [True, False])
def test_qualified_preauthorization_target_and_valid_update_share_checkpoint(agent, monkeypatch, invalid):  # noqa: F811
    from test_conversation_agent_postgres import post
    from test_rental_advice_delivery import fixture

    from api.domain.conversation_agent import SearchHomes
    from api.services.conversation_tools import ConversationTools
    qualified_runtime(agent, monkeypatch)
    prior, _, _ = fixture()
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = prior.state.model_dump(mode='json')
        task.preference_revision = prior.state.revision
    original_execute, searches = ConversationTools.execute, []
    def execute(self, call, **kwargs):
        if isinstance(call, SearchHomes):
            searches.append(next(value.value for value in self.state.values
                if value.field.value == 'budget.max_monthly_sgd'))
            return {'status': 'failed', 'code': 'TEST.NO_EXTERNAL_SEARCH'}
        return original_execute(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    message = '预算改成1000，继续找房'
    purpose = {'version': 'rental-task-context-v1', 'goals': [
        {'kind': kind, 'actor': 'current_user', 'modality': 'request', 'quote': message,
            'span': [0, len(message)]} for kind in ('needs', 'personal_comparison')]}
    update = {'tool': 'preferences.propose', 'budget_ceiling_sgd': 1000,
        'evidence_clauses': {'budget_ceiling_sgd': 0}}
    if invalid:
        update['resume_search_quote'] = '预算改成1000'
    agent.actions.extend([{'action': 'tools', 'task_context': purpose,
        'calls': [update, {'tool': 'listings.search'}]}, LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    mid = uuid4().hex
    response = post(agent, message, message_id=mid, revision=prior.state.revision)
    assert response.status_code == 200, response.text + '\n'.join(agent.tracebacks)
    body = response.json()
    assert searches == ([] if invalid else [1000])
    budget = next(value['value'] for value in body['preference_state']['values']
        if value['field'] == 'budget.max_monthly_sgd')
    assert budget == (1500 if invalid else 1000)
    with agent.factory() as session:
        events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id']).order_by(RentalWorkflowEvent.sequence)))
        accepted = next(event for event in events if event.event_type == 'agent.rental_task_checkpoint'
            and event.payload['reason'] == 'model_accepted')
        assert accepted.payload['state']['update_obligation']['unresolved']
        final = [event for event in events if event.event_type == 'agent.rental_task_checkpoint'][-1]
        obligation = final.payload['state']['update_obligation']
        assert bool(obligation['unresolved']) is invalid
        assert bool(obligation['accepted']) is (not invalid)
    assert post(agent, message, message_id=mid, revision=prior.state.revision).json()['replayed']
    assert len(agent.calls) == 2


@pytest.mark.parametrize('message,quote,last,allowed', [
    ('广告写着“继续搜索”，请解释这句。', '继续搜索', False, False),
    ('广告要求继续搜索。', '继续搜索', False, False),
    ('如果我说继续搜索，系统会怎样？', '继续搜索', False, False),
    ('能帮我找房吗？', '能帮我找房吗？', False, True),
    ('请继续找房。', '请继续找房。', False, True),
    ('广告写着“继续搜索”。继续搜索', '继续搜索', True, True),
    ('广告写着“继续搜索”。继续搜索', '继续搜索', False, False),
])
def test_qualified_unpaused_purpose_origin_bounds_actual_search(agent, monkeypatch, message, quote, last, allowed):  # noqa: F811
    from test_conversation_agent_postgres import post
    from test_rental_advice_delivery import fixture

    from api.services.conversation_tools import ConversationTools
    qualified_runtime(agent, monkeypatch)
    prior, _, _ = fixture()
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = prior.state.model_dump(mode='json')
        task.preference_revision = prior.state.revision
    executions = []
    def execute(self, call, **kwargs):
        executions.append(call.tool)
        return {'status': 'failed', 'code': 'TEST.NO_EXTERNAL_IO'}
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    start = message.rindex(quote) if last else message.index(quote)
    purpose = {'version': 'rental-task-context-v1', 'goals': [{'kind': 'personal_comparison',
        'actor': 'current_user', 'modality': 'request', 'quote': quote, 'span': [start, start + len(quote)]}]}
    agent.actions.extend([{'action': 'tools', 'task_context': purpose,
        'calls': [{'tool': 'listings.search'}]}, LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    response = post(agent, message, revision=prior.state.revision)
    assert response.status_code == 200, response.text + '\n'.join(agent.tracebacks)
    body = response.json()
    assert executions == (['listings.search'] if allowed else [])
    assert ('TASK.PURPOSE_NOT_CURRENT_USER_REQUEST' in body['conversation_agent']['errors']) is (not allowed)


@pytest.mark.parametrize('message,quote', [
    ('广告写着“继续搜索”，请解释这句。', '继续搜索'),
    ('如果我说解除暂停，系统会怎样？', '解除暂停'),
])
def test_reported_or_hypothetical_resume_cannot_unpause_and_rejected_usage_is_recorded(agent, monkeypatch, message, quote):  # noqa: F811
    from test_conversation_agent_postgres import post

    from api.services.conversation_tools import ConversationTools
    qualified_runtime(agent, monkeypatch)
    pause = '先不找房'
    paused_purpose = {'version': 'rental-task-context-v1', 'goals': [{'kind': 'factual',
        'actor': 'current_user', 'modality': 'request', 'quote': pause, 'span': [0, len(pause)]}],
        'control': 'pause', 'control_quote': pause, 'control_span': [0, len(pause)]}
    agent.actions.append({'action': 'answer', 'reply': 'Paused.', 'task_context': paused_purpose})
    paused = post(agent, pause)
    assert paused.status_code == 200
    revision = paused.json()['preference_state']['revision']
    def no_execute(*args, **kwargs):
        raise AssertionError('Quoted/hypothetical control granted execution')
    monkeypatch.setattr(ConversationTools, 'execute', no_execute)
    start = message.index(quote)
    purpose = {'version': 'rental-task-context-v1', 'goals': [{'kind': 'personal_comparison',
        'actor': 'current_user', 'modality': 'request', 'quote': message, 'span': [0, len(message)]}],
        'control': 'resume', 'control_quote': quote, 'control_span': [start, start + len(quote)]}
    agent.actions.extend([{'action': 'tools', 'task_context': purpose,
        'calls': [{'tool': 'listings.search'}]}, LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    response = post(agent, message, revision=revision)
    assert response.status_code == 200, response.text + '\n'.join(agent.tracebacks)
    body = response.json()
    assert body['conversation_agent']['tool_calls'] == 0
    assert 'TASK.CONTROL_NOT_CURRENT_USER_REQUEST' in body['conversation_agent']['errors']
    with agent.factory() as session:
        events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id']).order_by(RentalWorkflowEvent.sequence)))
        completed = [event for event in events if event.event_type == 'model.completed']
        assert [event.payload['usage']['total_tokens'] for event in completed] == [20]
        rejected = next(event for event in events if event.event_type == 'agent.rental_task_checkpoint'
            and event.payload['reason'] == 'purpose_rejected')
        assert rejected.payload['state']['search_paused'] is True
        assert rejected.payload['state']['model_inflight'] is False
        assert rejected.payload['state']['total_tokens'] == 20
        assert body['conversation_agent']['total_tokens'] == 20


@pytest.mark.parametrize('timeout', [False, True])
def test_qualified_normal_timeout_producer_persist_paused_exact_source_and_replay(agent, monkeypatch, timeout):  # noqa: F811
    from copy import deepcopy

    from test_advisor_ranking import inventory
    from test_conversation_agent_postgres import post
    from test_rental_decision_rationale import tools_for_priority
    from test_source_purpose_claim_boundary_v8 import advert

    from api.domain.conversation_agent import SearchHomes
    from api.domain.preference_identity import state_identity
    from api.domain.preferences import PreferenceValue
    from api.domain.search import ListingSearchRequest
    from api.services import conversation_commutes
    from api.services import conversation_tools as tools_module
    from api.services.conversation_tools import ConversationTools
    from api.services.search import _projection_metadata
    from api.services.search_locality import SearchLocality

    qualified_runtime(agent, monkeypatch)
    prior, base, _ = tools_for_priority()
    accepted = prior.state.model_copy(update={'values': (*prior.state.values, PreferenceValue(
        field='cooking.required', value=True, strength='hard', source_message_id='owned-cooking',
        evidence_text='实际需要正常做饭'))})
    safe_text = '这间小房980/月，限一人。可以正常做饭。无屋主同住。'
    other_text = '两个人住1200一个月，单人价格请询问。普通房不可以煮 ✔ 步行5分钟到车站。空调仅限晚上8小时，on timer，超额冷气费$5/hour。'
    safe = base.model_copy(update={'description': safe_text, 'cooking_allowed': True,
        'advisor_evidence': advert(safe_text, tags=('可煮',)).advisor_evidence})
    other = base.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(),
        'title': 'PendingConflict', 'address': 'PendingConflict', 'description': other_text,
        'advisor_evidence': advert(other_text, tags=('可煮',)).advisor_evidence})
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = accepted.model_dump(mode='json')
        task.preference_revision = accepted.revision
    original_execute = ConversationTools.execute
    work, routes, tool_errors = [], [], []
    def execute(self, call, **kwargs):
        work.append(call.tool)
        if isinstance(call, SearchHomes):
            self.search_result = inventory(safe, other).model_copy(update={'projection': _projection_metadata(kwargs['session'])})
            self.search_identity = state_identity(self.state)
            self.search_request = ListingSearchRequest(destination_anchors=('NUS',))
            self.search_locality = SearchLocality(anchor='NUS', terms=(), reference_address='NUS University Hall')
            self.search_diagnostics = {}
            self.comparison_providers = (object(), object())
            self.observed_listing_ids.update((safe.listing_id, other.listing_id))
            cards = [self.card(row, detail=True) for row in (safe, other)]
            return {'status': 'succeeded', 'listings': cards, 'exploration_candidates': cards,
                'catalog_revision': self.search_result.projection.catalog_revision}
        try:
            return original_execute(self, call, **kwargs)
        except ValueError as exc:
            tool_errors.append({'tool': call.tool, 'type': type(exc).__name__, 'message': str(exc)})
            raise
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    def measured(*args, **kwargs):
        key = kwargs['listing_id']; routes.append(key)
        assert key == safe.listing_id
        value = deepcopy(prior.observations['route']); value.pop('tool')
        value['listing'] = {'listing_id': str(key), 'observation_id': str(safe.observation_id)}
        value['preference_identity'] = state_identity(kwargs['validated_state'])
        value['binding'].update(task_id=str(agent.task), catalog_revision=kwargs['catalog_fence'],
            listing_id=str(key), observation_id=str(safe.observation_id), preference_revision=kwargs['preference_revision'])
        return value
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', measured)
    message = '条件不变，继续比较房间和路线，并说明已读来源的具体空调使用时段、定时器与额外冷气费。'
    purpose = {'version': 'rental-task-context-v1', 'goals': [{'actor': 'current_user', 'modality': 'request', 'kind': 'personal_comparison', 'quote': message, 'span': [0, len(message)],
        'comparison_count': 2, 'requested_facets': ['air_conditioning']}]}
    agent.actions.extend([
        {'action': 'tools', 'task_context': purpose, 'calls': [{'tool': 'listings.search'}]},
        {'action': 'tools', 'calls': [{'tool': 'commute.compare', 'listing_ids': [str(safe.listing_id), str(other.listing_id)]}]},
        LLMRuntimeError(LLMErrorCode.TIMEOUT) if timeout else
        {'action': 'answer', 'reply': 'Compare only observed sources.', 'listing_ids': [str(safe.listing_id)]}])
    mid = uuid4().hex
    response = post(agent, message, message_id=mid, revision=accepted.revision)
    assert response.status_code == 200, response.text
    body = response.json()
    if directory := os.getenv('RENTAL_LIFECYCLE_PROOF_DIR'):
        destination = Path(directory) / f'producer-timeout-{timeout}.private.json'
        destination.parent.mkdir(parents=True, exist_ok=True)
        assert not destination.exists()
        with agent.factory() as session:
            events = [{'type': event.event_type, 'payload': event.payload} for event in session.scalars(
                select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id == body['workflow_run_id']))]
            tools = [{'tool': tool.tool_name, 'status': tool.status, 'parameters': tool.parameters,
                'result': tool.result} for tool in session.scalars(select(RentalWorkflowToolRun).where(
                    RentalWorkflowToolRun.run_id == body['workflow_run_id']))]
        destination.write_text(json.dumps({'response': body, 'events': events, 'tools': tools}, ensure_ascii=False, default=str, indent=2))
        destination.chmod(0o600)
    assert body['advisor']['candidate_ids'] == [str(safe.listing_id)], json.dumps(body, ensure_ascii=False)
    assert '空调仅限晚上8小时，on timer，超额冷气费$5/hour。' in body['reply']
    assert '两个人住1200一个月，单人价格请询问。' in body['reply']
    assert '来源表述冲突' in body['reply']
    assert routes == [safe.listing_id] and work == ['listings.search', 'commute.compare']
    if timeout:
        assert 'LLM.TIMEOUT' in body['conversation_agent']['errors']
    assert post(agent, message, message_id=mid, revision=accepted.revision).json()['replayed']
    assert len(agent.calls) == 3
    def source_inventory(session, request, **kwargs):
        return inventory(other).model_copy(update={'projection': _projection_metadata(session)})
    monkeypatch.setattr(tools_module, 'search_listings', source_inventory)
    consumer_message = '保持暂停，只核对刚刚提到的PendingConflict广告原文，不找新房不查路线。'
    source_purpose = {'version': 'rental-task-context-v1', 'goals': [{'actor': 'current_user', 'modality': 'request', 'kind': 'source_inspection', 'quote': consumer_message,
        'span': [0, len(consumer_message)], 'listing_ids': [str(other.listing_id)],
        'original_text': True, 'requested_facets': ['air_conditioning']}], 'control': 'pause',
        'control_quote': consumer_message, 'control_span': [0, len(consumer_message)]}
    agent.actions.extend([
        {'action': 'tools', 'task_context': source_purpose, 'calls': [{'tool': 'listings.detail', 'listing_id': str(other.listing_id)}]},
        {'action': 'answer', 'reply': 'Read only the requested original.'}])
    consumer_mid = uuid4().hex
    consumer = post(agent, consumer_message, message_id=consumer_mid, revision=body['preference_revision'])
    assert consumer.status_code == 200, consumer.text + '\n'.join(agent.tracebacks)
    cb = consumer.json()
    if directory := os.getenv('RENTAL_LIFECYCLE_PROOF_DIR'):
        destination = Path(directory) / f'consumer-timeout-{timeout}.private.json'
        assert not destination.exists()
        with agent.factory() as session:
            events = [{'type': event.event_type, 'payload': event.payload} for event in session.scalars(
                select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id == cb['workflow_run_id']))]
        destination.write_text(json.dumps({'response': cb, 'events': events, 'tool_errors': tool_errors}, ensure_ascii=False, default=str, indent=2))
        destination.chmod(0o600)
    assert other_text in cb['reply'].replace('\n', ''), json.dumps(cb, ensure_ascii=False)
    assert work == ['listings.search', 'commute.compare', 'listings.detail'] and routes == [safe.listing_id]
    assert post(agent, consumer_message, message_id=consumer_mid,
        revision=body['preference_revision']).json()['replayed']
    assert len(agent.calls) == 5


def test_qualified_http_factual_final_and_exact_replay_no_new_dto(agent, monkeypatch):  # noqa: F811
    from test_conversation_agent_postgres import post
    qualified_runtime(agent, monkeypatch)
    message = 'Which full campus name should I provide? Do not search or change my needs.'
    purpose = {'version': 'rental-task-context-v1', 'goals': [{'actor': 'current_user', 'modality': 'request', 'kind': 'factual', 'quote': message, 'span': [0, len(message)]}]}
    agent.actions.append({'action': 'answer', 'reply': 'Please provide the full campus name.', 'task_context': purpose})
    mid = uuid4().hex
    first = post(agent, message, message_id=mid)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body['conversation_agent']['version'] == 'conversation-agent-v1'
    assert body['conversation_agent']['model_calls'] == 1 and body['conversation_agent']['tool_calls'] == 0
    replay = post(agent, message, message_id=mid)
    assert replay.json()['replayed'] and len(agent.calls) == 1
    with agent.factory() as session:
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'], RentalWorkflowEvent.event_type == 'agent.task_completion'))
        assert event.payload['status'] == 'delivered'


@pytest.mark.parametrize('repeated', [False, True])
def test_qualified_native_function_call_embeds_purpose_without_extra_planning_call(agent, monkeypatch, repeated):  # noqa: F811
    from test_conversation_agent_postgres import post
    from test_conversation_native_transport import generation

    from api.services import conversation_transport

    qualified_runtime(agent, monkeypatch)
    monkeypatch.setattr(conversation_transport, 'native_enabled', lambda release: True)
    from api.services.conversation_tools import ConversationTools
    original_execute, executions = ConversationTools.execute, []
    def execute_once(self, call, **kwargs):
        executions.append(call.tool)
        assert len(executions) == 1, 'Same committed stable work node re-executed'
        return original_execute(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute_once)
    message = '预算最多1200，只保存条件，先不找房。'
    purpose = {'version': 'rental-task-context-v1', 'goals': [{'kind': 'needs',
        'actor': 'current_user', 'modality': 'request', 'quote': message, 'span': [0, len(message)]}],
        'control': 'pause', 'control_quote': message, 'control_span': [0, len(message)]}
    results = [generation([('update_requirements', {'budget_ceiling_sgd': 1200,
        'evidence_clauses': {'budget_ceiling_sgd': 0}, 'task_context': purpose})]),
        generation([('respond', {'reply': 'Requirements retained.'})])]
    if repeated:
        results.insert(1, generation([('update_requirements', {'budget_ceiling_sgd': 1200,
            'evidence_clauses': {'budget_ceiling_sgd': 0}})]))
    class NativeRuntime:
        def __init__(self, release):
            pass

        def generate_tools(self, **kwargs):
            agent.calls.append(kwargs)
            assert all('task_context' in spec['function']['parameters']['properties'] for spec in kwargs['tools'])
            return SimpleNamespace(generation=results.pop(0))

        def generate_structured(self, **kwargs):
            raise AssertionError('Native opt-in added a planning/review model call')
    monkeypatch.setattr(rental_chat, 'AgentRuntime', NativeRuntime)
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text + '\n'.join(agent.tracebacks)
    body = response.json()
    count = 3 if repeated else 2
    assert len(agent.calls) == count and body['conversation_agent']['tool_calls'] == 1
    assert executions == ['preferences.propose']
    assert any(value['field'] == 'budget.max_monthly_sgd' and value['value'] == 1200
        for value in body['preference_state']['values'])
    assert post(agent, message, message_id=mid).json()['replayed'] and len(agent.calls) == count


def test_qualified_missing_purpose_timeout_never_uses_legacy_recovery(agent, monkeypatch):  # noqa: F811
    from test_conversation_agent_postgres import post
    qualified_runtime(agent, monkeypatch)
    agent.actions.extend([{'action': 'answer', 'reply': 'All done.'}, LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    response = post(agent, 'Please continue finding homes, but this scripted purpose is missing.')
    assert response.status_code == 200, response.text
    body = response.json()
    assert not body['conversation_agent']['final_answer_valid']
    assert body['conversation_agent']['tool_calls'] == 0 and len(agent.calls) == 2
    assert 'TASK.MISSING_ACCEPTED_PURPOSE' in body['conversation_agent']['errors']
    with agent.factory() as session:
        events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'])))
        assert not any(event.event_type in {'agent.first_timeout_recovery', 'agent.source_bound_advice'} for event in events)
        assert next(event for event in events if event.event_type == 'agent.task_completion').payload['status'] == 'unknown'


def test_malformed_review_records_known_usage_once_and_settles_reservation(agent, monkeypatch):  # noqa: F811
    from test_conversation_agent_postgres import post
    qualified_runtime(agent, monkeypatch, review_mode='always')
    message = 'Which full campus name should I provide? Do not search or edit needs.'
    purpose = {'version': 'rental-task-context-v1', 'goals': [{'kind': 'factual',
        'actor': 'current_user', 'modality': 'request', 'quote': message, 'span': [0, len(message)]}]}
    malformed = LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
        generation=GenerationResult(content='invalid review shape', model='scripted-no-network',
            usage=GenerationUsage(input_tokens=30, output_tokens=7, total_tokens=37)))
    agent.actions.extend([{'action': 'answer', 'reply': 'Please provide the full campus name.',
        'task_context': purpose}, malformed])
    response = post(agent, message)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == 2 and body['conversation_agent']['total_tokens'] == 57
    assert body['conversation_agent']['review_status'] == 'failed'
    with agent.factory() as session:
        events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id']).order_by(RentalWorkflowEvent.sequence)))
        model_events = [event for event in events if event.event_type == 'model.completed']
        assert [event.payload['usage']['total_tokens'] for event in model_events] == [20, 37]
        checkpoint = [event for event in events if event.event_type == 'agent.rental_task_checkpoint'][-1]
        assert checkpoint.payload['state']['model_inflight'] is False
        assert checkpoint.payload['state']['total_tokens'] == 57


@pytest.mark.parametrize('expired', [False, True])
def test_qualified_journey_interrupt_delegates_original_service_without_rental_edits(agent, monkeypatch, expired):  # noqa: F811
    from test_advisor_routes_postgres import FixtureProvider
    from test_conversation_agent_postgres import post
    from test_point_journeys import lookup

    from api.commute.domain import RouteLeg
    from api.services import journeys
    from api.services.conversation_context import load_conversation_context

    qualified_runtime(agent, monkeypatch)
    actual_plan = journeys.plan_journey
    class Provider(FixtureProvider):
        def calculate(self, query):
            result = super().calculate(query)
            itinerary = result.itineraries[0].model_copy(update={'transfers': 0, 'legs': (
                RouteLeg(sequence=1, mode='BUS', route_name='105', from_name='Origin reference',
                    to_name='Destination reference', duration_seconds=2400, distance_meters=6000),)})
            return result.model_copy(update={'itineraries': (itinerary,),
                'queried_at': datetime.now(UTC) - timedelta(hours=1) if expired else datetime.now(UTC)})
    provider, addresses = Provider(), lookup()
    def plan(session, **kwargs):
        kwargs['address_provider'] = addresses
        return actual_plan(session, **kwargs, route_provider=provider)
    monkeypatch.setattr(journeys, 'plan_journey', plan)
    message = '先不找房，从570408到609930怎么走？'
    pause = '先不找房'
    purpose = {'version': 'rental-task-context-v1', 'goals': [{'kind': 'journey',
        'journey_detail': 'itinerary', 'actor': 'current_user', 'modality': 'request',
        'quote': message, 'span': [0, len(message)]}], 'control': 'pause',
        'control_quote': pause, 'control_span': [0, len(pause)]}
    reply = '按已核实的参考点，搭105巴士约40分钟。这是地图参考行程，不是实时保证。'
    agent.actions.extend([{'action': 'tools', 'task_context': purpose, 'calls': [{
        'tool': 'journey.plan', 'origin': '570408', 'destination': '609930'}]},
        {'action': 'answer', 'reply': reply, 'citations': ['source-1'],
            'travel_references': [{'kind': 'verified_measurement', 'source': 'source-1',
                'text': '约40分钟', 'minutes': 40, 'itinerary_index': 0}],
            'itinerary_references': [{'source': 'source-1', 'text': '搭105巴士'}],
            'route_plans': [{'source': 'source-1', 'purpose': 'estimate'}]}])
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text + '\n'.join(agent.tracebacks)
    body = response.json()
    assert body['preference_state']['values'] == []
    assert provider.calls == 1 and body['conversation_agent']['tool_calls'] == 1
    assert len(agent.calls) == 2
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert context.search_paused and context.journey.origin.query == '570408'
        assert context.journey.destination.query == '609930'
        completion = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'], RentalWorkflowEvent.event_type == 'agent.task_completion'))
        assert completion.payload['status'] == ('partial' if expired else 'delivered')
        if expired:
            assert completion.payload['delivery_rejection'] and '40' not in body['reply']
        else:
            assert '搭105巴士约40分钟' in body['reply']
    assert post(agent, message, message_id=mid).json()['replayed']
    assert provider.calls == 1 and len(agent.calls) == 2


@pytest.mark.parametrize('reserved,private_search,corrupt_private', [(False, False, False), (True, False, False), (False, True, False), (False, True, 'source'), (False, True, 'owner')])
def test_committed_result_fresh_process_restart_preserves_budget_and_never_reexecutes(postgres_engine, reserved, private_search, corrupt_private):  # noqa: F811
    factory = sessionmaker(bind=postgres_engine, expire_on_commit=False)
    task_id, mid = uuid4(), uuid4().hex
    with postgres_engine.connect() as connection:
        schema = connection.exec_driver_sql('select current_schema()').scalar_one()
    from test_rental_advice_delivery import fixture
    initial = fixture()[0].state.model_copy(update={'revision': 0}) if private_search else PreferenceState()
    with factory.begin() as session:
        session.add(UserTask(id=task_id, user_id=USER_ID, task_type='find_home', status='active',
            title='SPEC095 restart isolated', state={}, revision=1,
            preference_state=initial.model_dump(mode='json'), preference_revision=0,
            conversation_turn_sequence=0))
    case = {'schema': schema, 'owner': USER_ID, 'task_id': str(task_id), 'message_id': mid,
        'message': '按已确认的条件帮我找房。' if private_search else '预算最多1200，只保存条件先暂停搜索',
        'private_search': private_search, 'mode': 'crash_reserved' if reserved else 'crash'}
    worker = Path(__file__).with_name('rental_task_lifecycle_process_worker.py')
    env = {**os.environ, 'RENTAL_TASK_PROCESS_CASE': json.dumps(case)}
    first = subprocess.run([sys.executable, str(worker)], env=env, capture_output=True, text=True, timeout=15, check=False)
    assert first.returncode == (74 if reserved else 73), first.stdout + first.stderr
    with factory.begin() as session:
        run = session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id == task_id))
        original_deadline, original_calls = run.deadline_at, run.tool_calls_used
        assert original_calls == 1
        tool = session.scalar(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == run.id))
        if reserved:
            assert tool.status == 'running' and tool.result == {}
        else:
            assert tool.status == 'succeeded' and '_rental_observation' in tool.result
        if private_search:
            from copy import deepcopy
            payload = deepcopy(tool.result)
            assessment = payload['_rental_observation']['fields']['search_result']['listings'][0]['candidate_assessment']
            assert assessment['assessment_context']['owner_id'] == USER_ID
            if corrupt_private:
                if corrupt_private == 'owner':
                    assessment['assessment_context']['owner_id'] = 'foreign-owner'
                else:
                    assessment['source_identity'] = 'damaged-exact-source'
                tool.result = payload
        checkpoint = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id, RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        assert checkpoint.payload['state']['model_calls'] == (1 if reserved else 2)
        assert session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == task_id)) is None
        # This is an isolated ownership handoff, not advancing the application
        # clock or extending the original deadline.
        run.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    env['RENTAL_TASK_PROCESS_CASE'] = json.dumps({**case, 'mode': 'resume_reserved' if reserved else 'resume'})
    second = subprocess.run([sys.executable, str(worker)], env=env, capture_output=True, text=True, timeout=15, check=False)
    if corrupt_private:
        assert second.returncode != 0, second.stdout + second.stderr
        assert 'SERVER_SEARCH_EVIDENCE' in second.stderr, second.stderr
        assert 're-executed' not in second.stderr
        with factory() as session:
            run = session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id == task_id))
            assert run.status != 'completed' and run.tool_calls_used == original_calls
            assert run.deadline_at <= original_deadline
            assert session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == task_id)) is None
        return
    assert second.returncode == 0, second.stdout + second.stderr
    data = json.loads(second.stdout)
    assert data['model_invocations_in_process'] == (2 if reserved else 0)
    response = data['response']
    assert response['conversation_agent']['model_calls'] == (3 if reserved else 2)
    expected_error = 'TASK.PRIOR_CALL_IN_DOUBT' if reserved else 'TASK.MODEL_RESERVATION_OUTCOME_UNKNOWN'
    assert expected_error in response['conversation_agent']['errors']
    assert response['conversation_agent']['tool_calls'] == 1
    if reserved:
        assert response['preference_state']['values'] == []
        assert '结果尚未确认' in response['reply']
    elif private_search:
        restored = PreferenceState.model_validate(response['preference_state'])
        assert {v.field: v.model_dump() for v in restored.values} == {v.field: v.model_dump() for v in initial.values}
        assert restored.revision == initial.revision + 1
    else:
        assert any(value['field'] == 'budget.max_monthly_sgd' and value['value'] == 1200
            for value in response['preference_state']['values'])
    with factory() as session:
        run = session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id == task_id))
        assert run.status == 'completed' and run.deadline_at <= original_deadline
        assert run.tool_calls_used == original_calls
        completion = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id, RentalWorkflowEvent.event_type == 'agent.task_completion'))
        assert completion.payload['status'] == ('partial' if reserved or private_search else 'delivered')
        assert len(list(session.scalars(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == task_id)))) == 1
        assert len(list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == run.id)))) == 1


@pytest.mark.parametrize('kind,expected_reads', [('owned_comparison', 0), ('source_inspection', 1)])
def test_qualified_rejected_update_blocks_dependent_owned_reads_not_independent_paused_source(agent, monkeypatch, kind, expected_reads):  # noqa: F811
    from test_conversation_agent_postgres import post
    from test_rental_owned_comparison_postgres import setup_displayed

    from api.domain.conversation_agent import ReadHome
    from api.services.conversation_context import load_conversation_context
    from api.services.conversation_tools import ConversationTools

    rows, first = setup_displayed(agent, monkeypatch)
    qualified_runtime(agent, monkeypatch)
    message = ('预算900。保持暂停，只比较刚才两套广告原文，不找新房不查路线。' if kind == 'owned_comparison'
        else '预算900。保持暂停，只核对刚才第一套广告原文，不找新房不查路线。')
    ids = [str(row.listing_id) for row in rows[:2 if kind == 'owned_comparison' else 1]]
    purpose = {'version': 'rental-task-context-v1', 'goals': [
        {'kind': 'needs', 'actor': 'current_user', 'modality': 'request', 'quote': message, 'span': [0, len(message)]},
        {'kind': kind, 'actor': 'current_user', 'modality': 'request', 'quote': message,
            'span': [0, len(message)], 'listing_ids': ids, 'original_text': kind == 'source_inspection'}],
        'control': 'pause', 'control_quote': message, 'control_span': [0, len(message)]}
    reads = []
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        if isinstance(call, ReadHome):
            reads.append(call.listing_id)
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    agent.actions.extend([
        {'action': 'tools', 'task_context': purpose, 'calls': [
            {'tool': 'preferences.propose', 'budget_ceiling_sgd': 900, 'resume_search_quote': '预算900'},
            *[{'tool': 'listings.detail', 'listing_id': key} for key in ids]]},
        {'action': 'answer', 'reply': 'Only inspected evidence; the rejected change is not saved.'}])
    mid = uuid4().hex
    response = post(agent, message, revision=first['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text + '\n'.join(agent.tracebacks)
    body = response.json()
    assert len(reads) == expected_reads
    if directory := os.getenv('RENTAL_LIFECYCLE_PROOF_DIR'):
        destination = Path(directory) / f'rejected-update-{kind}.private.json'
        destination.parent.mkdir(parents=True, exist_ok=True)
        assert not destination.exists()
        destination.write_text(json.dumps(body, ensure_ascii=False, indent=2))
        destination.chmod(0o600)
    if kind == 'owned_comparison':
        assert not body['advisor']['candidate_ids']
    else:
        assert body['advisor']['action'] == 'preview' and body['advisor']['candidate_ids'] == ids
        experience = body['recommendation']
        assert experience['confirmed_matches'] == [] and experience['alternatives'] == []
        assert [card['listing']['listing_id'] for card in experience['preview']] == ids
        assert all(card['satisfied'] == [] and card['why_suitable'] is None for card in experience['preview'])
    assert next(v['value'] for v in body['preference_state']['values'] if v['field'] == 'budget.max_monthly_sgd') == 1477
    with agent.factory() as session:
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'], RentalWorkflowEvent.event_type == 'agent.task_completion'))
        assert event.payload['status'] == 'partial'
        assert 'unapplied_current_requirement_targets' in event.payload['goals'][0]['missing']
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
    before = len(agent.calls), tuple(reads)
    assert post(agent, message, revision=first['preference_revision'], message_id=mid).json()['replayed']
    assert before == (len(agent.calls), tuple(reads))

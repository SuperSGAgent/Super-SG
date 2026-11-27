"""Actual v2 HTTP, committed budgets and replay; scripted visible model only."""
import json
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.config import settings
from api.llm.contracts import GenerationResult, GenerationUsage
from api.llm.schema_factorization import factor_schema
from api.persistence.models import (
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
)
from api.routes import rental_chat
from api.services import conversation_transport


def qualified_runtime(client, monkeypatch, *, native=False):
    from types import SimpleNamespace
    monkeypatch.setattr(settings, 'WORKFLOW_TIME_BUDGET_MS', 40000)
    monkeypatch.setattr(settings, 'RENTAL_AGENT_MAX_MODEL_CALLS', 4)
    monkeypatch.setattr(settings, 'RENTAL_AGENT_MAX_TOTAL_TOKENS', 40000)
    monkeypatch.setattr(conversation_transport, 'native_enabled', lambda release: native)
    original = rental_chat.resolve_agent_release_plan
    def resolve(*args, **kwargs):
        selected = original(*args, **kwargs)
        return replace(selected, served=replace(selected.served, policy={**selected.served.policy,
            'conversation_task_context_version': 'rental-task-context-v2',
            'conversation_review_mode': 'on_rejection'}))
    monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', resolve)
    class Runtime:
        def __init__(self, release):
            pass
        def generate_structured(self, **kwargs):
            client.calls.append(kwargs)
            assert kwargs['max_output_tokens'] == 800
            # Actual json_object transport needs its sole explicit schema.
            packet = json.loads(kwargs['messages'][0]['content'])
            from api.llm.schema_annotations import validation_schema
            assert packet['response_schema'] == factor_schema(validation_schema(kwargs['response_model'].model_json_schema()))
            assert 'source_clauses' in packet
            value = client.actions.pop(0)
            if isinstance(value, Exception):
                raise value
            raw = json.dumps(value, ensure_ascii=False)
            return SimpleNamespace(value=kwargs['response_model'].model_validate(value),
                generation=GenerationResult(content=raw, model='scripted-visible-no-network',
                    usage=GenerationUsage(input_tokens=50, output_tokens=23, total_tokens=73)))
        def generate_tools(self, **kwargs):
            client.calls.append(kwargs)
            assert kwargs['max_output_tokens'] == 800
            assert 'response_schema' not in json.loads(kwargs['messages'][0]['content'])
            assert [tool['function']['name'] for tool in kwargs['tools']] == ['understand_task']
            value = client.actions.pop(0)
            return SimpleNamespace(generation=GenerationResult(content=json.dumps({'role': 'assistant',
                'tool_calls': [{'id': 'one-understanding', 'type': 'function', 'function': {
                    'name': 'understand_task', 'arguments': json.dumps(value, ensure_ascii=False)}}]}),
                model='scripted-native-no-network', usage=GenerationUsage(input_tokens=50, output_tokens=23, total_tokens=73)))
    monkeypatch.setattr(rental_chat, 'AgentRuntime', Runtime)


def events_for(agent, body):  # noqa: F811
    import os
    from pathlib import Path
    with agent.factory() as session:
        events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id']).order_by(RentalWorkflowEvent.sequence)))
        if directory := os.getenv('TASK_V2_EVIDENCE_DIR'):
            path = Path(directory) / (body['workflow_run_id'] + '.private.json')
            path.parent.mkdir(parents=True, exist_ok=True)
            tools = list(session.scalars(select(RentalWorkflowToolRun).where(
                RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
            assert not path.exists()
            path.write_text(json.dumps({'response': body, 'events': [{'type': event.event_type,
                'payload': event.payload} for event in events], 'tools': [{'tool': tool.tool_name,
                'status': tool.status, 'parameters': tool.parameters, 'result': tool.result} for tool in tools]},
                ensure_ascii=False, default=str, indent=2))
            path.chmod(0o600)
        return events


def test_sparse_intake_preserves_real_clarification_one_model_zero_tools_and_replay(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    message = '我想租房，能帮我吗？'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'reply': '可以，请告诉我预算和通常去的学校或工作地点。'})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert '请告诉我预算' in body['reply']
    assert len(agent.calls) == 1 and body['conversation_agent']['tool_calls'] == 0
    assert body['preference_state']['values'] == []
    proof = next(event.payload for event in events_for(agent, body) if event.event_type == 'agent.task_completion')
    assert proof['status'] != 'delivered'
    assert post(agent, message, message_id=mid).json()['replayed']
    assert len(agent.calls) == 1


def test_needs_saved_is_not_whole_task_complete_one_model_one_tool(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    message = '一个人住。'
    agent.actions.append({'task_context': proposal('一个人住', 'needs'), 'changes': {'occupants': 1}, 'reply': ''})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == 1 and body['conversation_agent']['tool_calls'] == 1
    assert next(value['value'] for value in body['preference_state']['values'] if value['field'] == 'household.occupants') == 1
    events = events_for(agent, body)
    proof = next(event.payload for event in events if event.event_type == 'agent.task_completion')
    assert proof['status'] == 'needs_saved'
    assert 'TASK_COMPLETE' not in body['advisor']['reason_codes']
    visible = [event for event in events if event.event_type == 'agent.task_visible_proposal']
    assert len(visible) == 1 and visible[0].payload['status'] == 'accepted'
    assert visible[0].payload['visible_arguments']['changes'] == {'occupants': 1}
    with agent.factory() as session:
        run = session.get(RentalWorkflowRun, body['workflow_run_id'])
        nodes = list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == run.id)))
        assert run.tool_calls_used == 1
        assert sum(event.event_type == 'model.completed' for event in events) == 1
        assert [node.tool_name for node in nodes] == ['preferences.propose']
    assert post(agent, message, message_id=mid).json()['replayed']
    assert len(agent.calls) == 1


def install_inventory_io(agent, monkeypatch):  # noqa: F811
    """Mock external facts, not task compiler/reservations/result hydration."""
    from copy import deepcopy

    from test_advisor_ranking import inventory
    from test_dynamic_places import point
    from test_rental_advice_delivery import fixture

    from api.domain.conversation_agent import SearchHomes
    from api.domain.preference_identity import state_identity
    from api.domain.rental_decision import decision_evidence
    from api.services import conversation_commutes, conversation_tools, dynamic_places
    from api.services.conversation_tools import ConversationTools
    from api.services.search import _projection_metadata
    from api.services.search_locality import SearchLocality

    prior, row, _ = fixture(quote='普通房，单人900/月。', offer_quote='单人900/月', amount=900)
    other = row.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(), 'title': 'SecondSource'})
    rows, calls, measured_ids = (row, other), [], []
    monkeypatch.setattr(conversation_tools, 'address_provider', lambda: object())
    monkeypatch.setattr(dynamic_places.OwnedPlaceLookup, 'resolve', lambda self, query:
        point('NUS UNIVERSITY HALL').model_copy(update={'query_text': query}))
    monkeypatch.setattr(conversation_tools, 'resolve_owned_locality', lambda *args, **kwargs:
        SearchLocality(anchor='NUS', terms=(), reference_address='NUS University Hall'))
    def source_inventory(session, request, **kwargs):
        projection = _projection_metadata(session)
        context = kwargs['assessment_context']
        current = tuple(candidate.model_copy(update={'candidate_assessment': decision_evidence(
            candidate, context.state, reports=context.reports,
            owner_id=context.owner_id, task_id=context.task_id, context_epoch=context.context_epoch,
            catalog_revision=projection.catalog_revision)}) for candidate in rows)
        return inventory(*current).model_copy(update={'projection': projection})
    monkeypatch.setattr(conversation_tools, 'search_listings', source_inventory)
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        calls.append(call.tool)
        result = original(self, call, **kwargs)
        if isinstance(call, SearchHomes):
            self.comparison_providers = (object(), object())
        return result
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    def measured(*args, **kwargs):
        key = kwargs['listing_id']; measured_ids.append(key)
        candidate = next(item for item in rows if item.listing_id == key)
        value = deepcopy(prior.observations['route']); value.pop('tool')
        value['destination_reference']['address'] = 'NUS University Hall'
        value['listing'] = {'listing_id': str(key), 'observation_id': str(candidate.observation_id)}
        value['preference_identity'] = state_identity(kwargs['validated_state'])
        value['binding'].update(task_id=str(agent.task), catalog_revision=kwargs['catalog_fence'],
            listing_id=str(key), observation_id=str(candidate.observation_id), preference_revision=kwargs['preference_revision'])
        return value
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', measured)
    return rows, calls, measured_ids


@pytest.mark.parametrize('native', [False, True])
def test_single_understanding_drains_four_dependencies_without_personal_final_author(agent, monkeypatch, native):  # noqa: F811
    qualified_runtime(agent, monkeypatch, native=native)
    rows, calls, measured = install_inventory_io(agent, monkeypatch)
    from api.domain import rental_portfolio_selection
    selections = []
    original_select = rental_portfolio_selection.select_portfolio
    def track_selection(*args, **kwargs):
        result = original_select(*args, **kwargs)
        selections.append(result)
        return result
    monkeypatch.setattr(rental_portfolio_selection, 'select_portfolio', track_selection)
    message = '一个人住，预算最多1500，去NUS，请帮我找两个房间。'
    purpose = proposal('一个人住', 'needs')
    purpose['goals'] += proposal('请帮我找两个房间', requested_count=2, comparison_count=4)['goals']
    agent.actions.append({'task_context': purpose,
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1500, 'school': 'NUS'}, 'reply': ''})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert calls == ['preferences.propose', 'places.lookup', 'listings.search', 'commute.compare'], json.dumps(body, ensure_ascii=False)
    assert len(agent.calls) == 1 and body['conversation_agent']['model_calls'] == 1
    assert set(measured) == {row.listing_id for row in rows}
    assert body['conversation_agent']['tool_calls'] == 4
    assert set(body['advisor']['candidate_ids']) == {str(row.listing_id) for row in rows}, json.dumps(body, ensure_ascii=False)
    assert body['conversation_agent']['total_tokens'] == 73
    proof = next(event.payload for event in events_for(agent, body) if event.event_type == 'agent.task_completion')
    assert proof['status'] == 'delivered'
    assert selections and all(len(item.selected_ids) <= 2 for item in selections)
    assert post(agent, message, message_id=mid).json()['replayed']
    assert len(agent.calls) == 1 and len(calls) == 4
    # Next turn reads only the selected disclosed source while paused; no route
    # or new-personal-fit authority is inferred from the factual preview.
    source_message = '先暂停找房。只读刚才第一套广告原文。'
    source = proposal('只读刚才第一套广告原文', 'source_inspection',
        listing_ids=[body['advisor']['candidate_ids'][0]], original_text=True)
    source.update(control='pause', control_quote='先暂停找房')
    agent.actions.append({'task_context': source, 'reply': ''})
    source_mid = uuid4().hex
    consumer = post(agent, source_message, revision=body['preference_revision'], message_id=source_mid)
    assert consumer.status_code == 200, consumer.text
    cb = consumer.json()
    events_for(agent, cb)
    assert calls == ['preferences.propose', 'places.lookup', 'listings.search', 'commute.compare', 'listings.detail'], json.dumps(cb, ensure_ascii=False)
    assert cb['advisor']['action'] == 'preview'
    assert cb['advisor']['candidate_ids'] == [body['advisor']['candidate_ids'][0]]
    assert cb['recommendation']['preview'][0]['satisfied'] == []
    assert cb['recommendation']['preview'][0]['why_suitable'] is None
    assert len(agent.calls) == 2 and len(measured) == 2
    assert post(agent, source_message, revision=body['preference_revision'], message_id=source_mid).json()['replayed']
    assert len(agent.calls) == 2


@pytest.mark.parametrize('reserved', [False, True])
def test_v2_fresh_process_committed_and_unknown_nodes_never_reexecute(postgres_engine, reserved):  # noqa: F811
    import os
    import subprocess
    import sys
    from datetime import UTC, datetime, timedelta
    from pathlib import Path

    from rental_chat_test_support import USER_ID
    from sqlalchemy.orm import sessionmaker

    from api.domain.preferences import PreferenceState
    from api.persistence.models import RentalPreferenceTurn, UserTask
    factory = sessionmaker(bind=postgres_engine, expire_on_commit=False)
    task_id, mid = uuid4(), uuid4().hex
    with postgres_engine.connect() as connection:
        schema = connection.exec_driver_sql('select current_schema()').scalar_one()
    with factory.begin() as session:
        session.add(UserTask(id=task_id, user_id=USER_ID, task_type='find_home', status='active',
            title='SPEC095 v2 bounded fresh process', state={}, revision=1,
            preference_state=PreferenceState().model_dump(mode='json'), preference_revision=0,
            conversation_turn_sequence=0))
    case = {'schema': schema, 'owner': USER_ID, 'task_id': str(task_id), 'message_id': mid,
        'message': '一个人住。', 'mode': 'crash_reserved' if reserved else 'crash_result'}
    worker = Path(__file__).with_name('rental_task_lifecycle_v2_process_worker.py')
    env = {**os.environ, 'RENTAL_TASK_PROCESS_CASE': json.dumps(case)}
    first = subprocess.run([sys.executable, str(worker)], env=env, capture_output=True, text=True, timeout=15, check=False)
    assert first.returncode == (74 if reserved else 73), first.stdout + first.stderr
    with factory.begin() as session:
        run = session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id == task_id))
        original_deadline = run.deadline_at
        assert run.tool_calls_used == 1
        tool = session.scalar(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == run.id))
        assert tool.status == ('running' if reserved else 'succeeded')
        checkpoint = session.scalar(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id == run.id,
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint').order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        assert checkpoint.payload['state']['model_calls'] == 1
        assert checkpoint.payload['state']['total_tokens'] == 73
        assert session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == task_id)) is None
        run.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    env['RENTAL_TASK_PROCESS_CASE'] = json.dumps({**case, 'mode': 'resume'})
    second = subprocess.run([sys.executable, str(worker)], env=env, capture_output=True, text=True, timeout=15, check=False)
    assert second.returncode == 0, second.stdout + second.stderr
    data = json.loads(second.stdout); body = data['response']
    assert data['model_invocations_in_process'] == 0
    assert body['conversation_agent']['model_calls'] == 1
    assert body['conversation_agent']['total_tokens'] == 73
    assert body['conversation_agent']['tool_calls'] == 1
    assert bool(body['preference_state']['values']) is (not reserved)
    if reserved:
        assert 'TASK.PRIOR_CALL_IN_DOUBT' in body['conversation_agent']['errors']
    with factory() as session:
        run = session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id == task_id))
        assert run.deadline_at == original_deadline and run.tool_calls_used == 1


@pytest.mark.parametrize('known', [True, False])
def test_rejected_visible_invalid_envelope_or_timeout_keeps_real_usage_and_no_execution(agent, monkeypatch, known):  # noqa: F811
    from api.llm.contracts import LLMErrorCode, LLMRuntimeError
    qualified_runtime(agent, monkeypatch)
    generation = GenerationResult(content=json.dumps({'tool_calls': 17}), model='scripted-visible-no-network',
        usage=GenerationUsage(total_tokens=73)) if known else None
    agent.actions.append(LLMRuntimeError(LLMErrorCode.TIMEOUT, generation=generation,
        validation_issues=({'path': 'tool_calls', 'reason': 'invalid_shape'},)))
    response = post(agent, '请帮我找两个房间。')
    assert response.status_code == 200, response.text
    body = response.json(); events = events_for(agent, body)
    assert len(agent.calls) == 1 and body['conversation_agent']['tool_calls'] == 0
    assert body['conversation_agent']['total_tokens'] == (73 if known else 0)
    completed = [event for event in events if event.event_type == 'model.completed']
    assert len(completed) == int(known)
    visible = [event.payload for event in events if event.event_type == 'agent.task_visible_proposal']
    assert len(visible) == 1 and visible[0]['available'] is known
    if known:
        assert visible[0]['visible_invalid_tool_calls'] == 17
        assert visible[0]['issues'] == [{'path': 'tool_calls', 'reason': 'invalid_shape'}]
    checkpoints = [event.payload['state'] for event in events if event.event_type == 'agent.rental_task_checkpoint']
    assert checkpoints[-1]['model_inflight'] is (not known)
    assert next(event.payload for event in events if event.event_type == 'agent.task_completion')['status'] != 'delivered'


@pytest.mark.parametrize('failed_tool', ['listings.search', 'commute.compare'])
def test_compiled_dependency_failure_cannot_be_closed_by_successful_needs_receipt(agent, monkeypatch, failed_tool):  # noqa: F811
    from api.services.conversation_tools import ConversationTools
    qualified_runtime(agent, monkeypatch)
    _, calls, measured = install_inventory_io(agent, monkeypatch)
    actual = ConversationTools.execute
    def fail(self, call, **kwargs):
        if call.tool == failed_tool:
            calls.append(call.tool)
            raise ValueError('TEST.SCRIPTED_DEPENDENCY_FAILED')
        return actual(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', fail)
    message = '一个人住，预算最多1500，去NUS，请帮我找两个房间。'
    purpose = proposal('一个人住', 'needs')
    purpose['goals'] += proposal('请帮我找两个房间', requested_count=2, comparison_count=4)['goals']
    agent.actions.append({'task_context': purpose,
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1500, 'school': 'NUS'}, 'reply': ''})
    response = post(agent, message)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == 1 and calls.count(failed_tool) == 1
    assert not measured and body['advisor']['candidate_ids'] == []
    assert next(value['value'] for value in body['preference_state']['values'] if value['field'] == 'household.occupants') == 1
    proof = next(event.payload for event in events_for(agent, body) if event.event_type == 'agent.task_completion')
    assert proof['status'] == 'partial'
    assert 'TASK_COMPLETE' not in body['advisor']['reason_codes']
    assert body['conversation_agent']['tool_calls'] == (3 if failed_tool == 'listings.search' else 4)

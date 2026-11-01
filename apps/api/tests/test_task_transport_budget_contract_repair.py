"""Finite wire-equivalence controls; never live provider/DB requests."""
import json
from copy import deepcopy

import pytest
from pydantic import ValidationError

from api.llm.schema_annotations import validation_schema
from api.llm.schema_factorization import expand_factored_schema, factor_schema
from api.services.conversation_transport import TaskUnderstandingV2


def test_standard_factorization_roundtrips_full_v2_descriptions_and_constraints():
    full = validation_schema(TaskUnderstandingV2.model_json_schema())
    before = deepcopy(full)
    wire = factor_schema(full)
    assert full == before
    assert expand_factored_schema(wire) == full
    assert len(json.dumps(wire)) < len(json.dumps(full))
    assert TaskUnderstandingV2.model_validate({'changes': {'occupants': 1}}).changes.occupants == 1
    with pytest.raises(ValidationError):
        TaskUnderstandingV2.model_validate({'changes': {'occupants': '1'}})
    with pytest.raises(ValidationError):
        TaskUnderstandingV2.model_validate({'foreign': True})


def test_literals_property_names_and_local_existing_references_are_not_rewritten():
    repeated = {'type': 'string', 'enum': ['a'*120, 'b'*120], 'description': 'exact policy'}
    full = {'type': 'object', 'properties': {'title': deepcopy(repeated), 'default': deepcopy(repeated),
        'literal': {'const': {'title': deepcopy(repeated), 'examples': deepcopy(repeated)}},
        'existing': {'$ref': '#/$defs/old'}}, 'required': ['title'], 'additionalProperties': False,
        '$defs': {'old': {'type': 'integer', 'minimum': 7}}}
    wire = factor_schema(full)
    assert expand_factored_schema(wire) == full
    assert wire['properties']['literal'] == full['properties']['literal']
    assert wire['properties']['existing'] == {'$ref': '#/$defs/old'}
    assert wire['required'] == ['title'] and wire['additionalProperties'] is False


@pytest.mark.parametrize('keyword,value', [('$id', 'https://fixture.invalid/schema'),
    ('$anchor', 'origin'), ('$dynamicRef', '#origin'), ('$ref', 'https://fixture.invalid/schema')])
def test_nonlocal_reference_semantics_not_factored(keyword, value):
    schema = {keyword: value, 'description': 'unchanged'}
    assert factor_schema(schema) == schema


def test_reserved_factor_namespace_is_not_mistaken_for_generated_authority():
    full = {'$defs': {'_wire_shared_existing': {'const': 'literal'}},
        'properties': {'x': {'$ref': '#/$defs/_wire_shared_existing'}}}
    assert factor_schema(full) == full


def test_listing_reference_is_expressible_without_an_independent_trip():
    from api.services.conversation_transport import decode_understanding_v2
    quote = '请找两个不同的房间'
    step = decode_understanding_v2({'task_context': {'version': 'rental-task-context-v2',
        'goals': [{'kind': 'personal_comparison', 'actor': 'current_user', 'modality': 'request',
            'quote': quote, 'requested_count': 2, 'display_count': 2}]}}, message=quote)
    assert [goal.kind for goal in step.purpose.goals] == ['personal_comparison']
    assert not step.calls


def test_ambiguous_journey_goal_gets_typed_clarification_not_an_invented_trip():
    from api.services.conversation_transport import (
        TaskUnderstandingRejectionV2,
        decode_understanding_v2,
    )
    message = '请找两个房间，帮我查从榜鹅地铁站到兀兰地铁站的公共交通。'
    goals = [{'kind': 'personal_comparison', 'actor': 'current_user', 'modality': 'request',
        'quote': '请找两个房间'}, {'kind': 'journey', 'actor': 'current_user', 'modality': 'request',
        'quote': '帮我查从榜鹅地铁站到兀兰地铁站的公共交通', 'journey_detail': 'duration'}]
    proposal = {'task_context': {'version': 'rental-task-context-v2', 'goals': goals}, 'journey': None}
    with pytest.raises(TaskUnderstandingRejectionV2) as caught:
        decode_understanding_v2(proposal, message=message)
    assert caught.value.validation_issues[0]['reason'] == 'TASK.JOURNEY_SCOPE_UNRESOLVED'
    assert proposal['journey'] is None and len(proposal['task_context']['goals']) == 2
    proposal['journey'] = {'tool': 'journey.plan', 'origin': '榜鹅地铁站', 'destination': '兀兰地铁站'}
    step = decode_understanding_v2(proposal, message=message)
    assert [goal.kind for goal in step.purpose.goals] == ['personal_comparison', 'journey']
    assert step.calls[0].origin == '榜鹅地铁站'
    proposal['journey'].pop('origin')
    step = decode_understanding_v2(proposal, message=message)
    assert step.calls[0].origin is None  # Existing owned-endpoint validator must resolve or ask.


def test_server_machine_json_preserves_source_constraints_and_order_without_new_refs():
    from api.services.rental_task_lifecycle import task_machine_json
    value = {'source': '禁止煮饭，冷气8小时，timer，额外$5/hour。',
        'rows': [{'id': 'owned', 'scope': None}, {'id': 'foreign', 'scope': False}],
        'accepted': {'budget': 1500}, 'rejected': ['profile', 'cooking.required']}
    assert json.loads(task_machine_json(value)) == value
    assert len(task_machine_json(value).encode()) < len(json.dumps(value, ensure_ascii=False).encode())
    assert value['rows'][0]['scope'] is None and value['rows'][1]['scope'] is False


def test_membership_actual_request_bytes_equal_admission_after_structured_compiler(monkeypatch):
    import hashlib
    from types import SimpleNamespace

    import httpx

    from api.config import settings
    from api.llm import chatgpt_plan
    from api.llm.contracts import ModelEndpoint
    from api.llm.runtime import AgentRuntime
    from api.services.conversation_transport import native_tool_specs
    from api.services.rental_task_lifecycle import (
        model_input_admission,
        task_machine_json,
    )
    endpoint = ModelEndpoint('openai', chatgpt_plan.ORIGIN, 'gpt-6.1-sol', '', None,
        {'chatgpt_plan': True, 'json_object': True, 'json_schema': False}, True)
    release = SimpleNamespace(primary=endpoint, fallback=None, policy={'allowed_roles': ['rental_conversation'],
        'max_output_tokens': 800, 'reasoning_effort': 'low'}, prompt=lambda role: 'Keep original source and authority.')
    schema = native_tool_specs(task_context='rental-task-context-v2')[0]['function']['parameters']
    raw_user = '我想租房。广告写着“不要改预算”。'
    messages = [{'role': 'system', 'content': task_machine_json({'task_protocol': 'rental-task-context-v2',
        'response_schema': schema})}, {'role': 'user', 'content': raw_user}]
    before = deepcopy(messages)
    admitted = model_input_admission(release, messages=messages, response_model=TaskUnderstandingV2,
        schema_name='rental_task_understanding_v2', spent=73, token_limit=40000)
    assert admitted['admitted']
    captured = []
    def handler(request):
        captured.append(request.content)
        body = {'status': 'completed', 'model': 'gpt-6.1-sol', 'output': [{'type': 'message',
            'content': [{'type': 'output_text', 'text': '{"reply":"你的房租上限是多少？"}'}]}],
            'usage': {'input_tokens': 31, 'output_tokens': 42, 'total_tokens': 73}}
        return httpx.Response(200, text='data: '+json.dumps({'type': 'response.completed', 'response': body})+'\n\n')
    client = httpx.Client
    monkeypatch.setattr(chatgpt_plan.httpx, 'Client', lambda **kwargs: client(
        **kwargs, transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(chatgpt_plan, '_access_token', lambda timeout: 'fixture-never-sent-to-network')
    monkeypatch.setattr(settings, 'CHATGPT_PLAN_LOCAL_ENABLED', True)
    monkeypatch.setattr(settings, 'APP_ENV', 'test')
    monkeypatch.setattr(settings, 'CHATGPT_PLAN_CREDENTIALS_FILE', 'fixture-not-read')
    result = AgentRuntime(release).generate_structured(role='rental_conversation', prompt_role='rental_task_v2',
        messages=messages, response_model=TaskUnderstandingV2, schema_name='rental_task_understanding_v2',
        max_output_tokens=800)
    assert len(captured) == 1
    assert len(captured[0]) == admitted['submitted_bytes']
    assert hashlib.sha256(captured[0]).hexdigest() == admitted['submitted_sha256']
    payload = json.loads(captured[0])
    assert payload['input'][-1] == {'role': 'user', 'content': raw_user}
    assert payload['text']['format']['type'] == 'json_object'
    assert result.generation.usage.total_tokens == 73 and messages == before
    assert not model_input_admission(release, messages=messages, response_model=TaskUnderstandingV2,
        schema_name='rental_task_understanding_v2', spent=39999, token_limit=40000)['admitted']


@pytest.mark.parametrize('lane', ['json_object', 'json_schema', 'native'])
def test_compatible_wire_exact_hash_for_structured_and_native_lanes(monkeypatch, lane):
    import hashlib
    from types import SimpleNamespace

    import httpx

    from api.llm import openai_compatible
    from api.llm.contracts import ModelEndpoint
    from api.llm.runtime import AgentRuntime
    from api.services.conversation_transport import native_tool_specs
    from api.services.rental_task_lifecycle import model_input_admission

    ep = ModelEndpoint('openai', 'https://fixture.invalid/v1', 'gpt-6.1-sol', '', None,
        {'json_schema': lane == 'json_schema', 'json_object': True})
    release = SimpleNamespace(primary=ep, fallback=None,
        policy={'allowed_roles': ['rental_conversation'], 'reasoning_effort': 'low'},
        prompt=lambda role: 'Actual policy stays intact.')
    messages = [{'role': 'system', 'content': '{"state":{"budget":1500}}'},
        {'role': 'user', 'content': '原句、不删原始条件。'}]
    tools = native_tool_specs(task_context='rental-task-context-v2') if lane == 'native' else None
    budget = model_input_admission(release, messages=messages, response_model=TaskUnderstandingV2,
        schema_name='rental_task_understanding_v2', tools=tools, spent=73, token_limit=40000)
    captured = []
    def handler(request):
        captured.append(request.content)
        return httpx.Response(200, json={'model': 'gpt-6.1-sol', 'choices': [{'finish_reason': 'stop',
            'message': {'role': 'assistant', 'content': '{"reply":"ok"}'}}],
            'usage': {'total_tokens': 73}})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(openai_compatible.httpx, 'post', client.post)
    runtime = AgentRuntime(release)
    if lane == 'native':
        runtime.generate_tools(role='rental_conversation', prompt_role='rental_task_v2',
            messages=messages, tools=tools, tool_choice='required', max_output_tokens=800)
    else:
        runtime.generate_structured(role='rental_conversation', prompt_role='rental_task_v2', messages=messages,
            response_model=TaskUnderstandingV2, schema_name='rental_task_understanding_v2', max_output_tokens=800)
    client.close()
    assert len(captured) == 1
    assert len(captured[0]) == budget['submitted_bytes']
    assert hashlib.sha256(captured[0]).hexdigest() == budget['submitted_sha256']


def preference_view_fixture():
    from types import SimpleNamespace

    from api.domain.preferences import PreferenceState
    from api.services.conversation_tools import model_state_view

    tools = SimpleNamespace(state=PreferenceState(revision=3), notes={},
        task_state=SimpleNamespace(nodes=[SimpleNamespace(tool='preferences.propose', status='succeeded')]))
    result = {'status': 'staged_not_committed', 'preferences': model_state_view(tools.state), 'notes': [],
        'context_reset': False, 'unknown_future_field': {'source': 'exact-owned-source', 'quote': '冷气8小时，timer，$5/hour'},
        'rejected': ['cooking.required'], '_rental_observation': {'source_id': 'owned', 'listing_id': 'listing'}}
    return tools, [{'tool': 'preferences.propose', 'result': result}]


def test_applied_preferences_use_current_packet_once_but_canonical_result_is_unmodified():
    from api.services.rental_task_lifecycle import (
        task_compiled_results_view,
        task_model_state_view,
    )

    tools, results = preference_view_fixture()
    before = deepcopy(results)
    projected = task_compiled_results_view(results, tools)
    result = projected[0]['result']
    assert results == before
    assert 'preferences' not in result and 'notes' not in result
    assert result['_model_receipt']['status'] == 'applied_staged_not_committed'
    assert result['_model_receipt']['accepted_needs_revision'] == 3
    assert result['rejected'] == ['cooking.required']
    assert result['_rental_observation'] == results[0]['result']['_rental_observation']
    assert result['unknown_future_field'] == results[0]['result']['unknown_future_field']
    accepted, notes = task_model_state_view(tools)
    old = before[0]['result']['preferences']
    assert accepted == {**old, 'values': [{k: v for k, v in value.items() if k != 'quote'} for value in old['values']]}
    assert json.loads(json.dumps(notes['items'])) == before[0]['result']['notes']


@pytest.mark.parametrize('fault', ['revision', 'profile', 'notes', 'pending', 'failed', 'unapplied', 'not_preferences'])
def test_mismatched_or_unapplied_receipts_retain_complete_context(fault):
    from api.services.rental_task_lifecycle import task_compiled_results_view

    tools, results = preference_view_fixture()
    result = results[0]['result']
    if fault == 'revision':
        result['preferences']['revision'] += 1
    elif fault == 'profile':
        result['preferences']['profile'] = 'professional'
    elif fault == 'notes':
        result['notes'] = [{'quote': 'not the current notes'}]
    elif fault == 'pending':
        result['preferences']['pending_clarifications'] = ['unknown current dependency']
    elif fault == 'failed':
        result['status'] = 'failed'
    elif fault == 'unapplied':
        tools.task_state.nodes[0].status = 'running'
    else:
        results[0]['tool'] = 'listings.detail'
    assert task_compiled_results_view(results, tools) == results


@pytest.mark.parametrize('native', [False, True])
def test_actor_context_is_server_only_and_forwarded_without_rewriting_current_evidence(monkeypatch, native):
    from types import SimpleNamespace

    from api.llm.contracts import GenerationResult, GenerationUsage
    from api.services import conversation_transport

    message = '我一个人住。'
    value = {'task_context': {'version': 'rental-task-context-v2', 'goals': [{'kind': 'needs',
        'actor': 'current_user', 'modality': 'statement', 'quote': '我一个人住'}]},
        'changes': {'occupants': 1}}
    actor = object()
    owner = {'owner_id': 'owned-user', 'task_id': 'owned-task', 'epoch': 0, 'message_id': 'current'}
    observed = []
    def resolution(changes, original, **kwargs):
        observed.append((original, kwargs))
        return SimpleNamespace(accepted_action=None)
    monkeypatch.setattr(conversation_transport, 'resolve_need_changes', resolution)
    if native:
        arguments = json.dumps(value, ensure_ascii=False)
        generation = GenerationResult(json.dumps({'tool_calls': [{'id': 'one-visible-call',
            'function': {'name': 'understand_task', 'arguments': arguments}}]}), 'fixture', GenerationUsage(total_tokens=73))
        step, _, _ = conversation_transport.native_step(generation, message=message,
            task_context='rental-task-context-v2', actor_context=actor, owned_context=owner)
    else:
        generation = GenerationResult(json.dumps(value, ensure_ascii=False), 'fixture', GenerationUsage(total_tokens=73))
        step = conversation_transport.json_step(SimpleNamespace(value=TaskUnderstandingV2.model_validate(value),
            generation=generation), message=message, task_context='rental-task-context-v2',
            actor_context=actor, owned_context=owner)
    assert step.purpose.goals[0].quote == '我一个人住'
    assert observed[0][0] == message
    assert observed[0][1]['actor_context'] is actor and observed[0][1]['owned_context'] is owner
    with pytest.raises(ValidationError):
        TaskUnderstandingV2.model_validate({**value, 'actor_context': {'task_id': 'foreign'}})

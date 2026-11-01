"""Actual JSON-object capability branch with compact schema; no real generation."""
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from test_conversation_native_transport import generation
from test_task_purpose_v2_binding import proposal

from api.domain.preferences import PreferenceState
from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMRuntimeError,
    ModelEndpoint,
)
from api.llm.openai_compatible import OpenAICompatibleAdapter
from api.services.conversation_transport import (
    TASK_CONTEXT_VERSION_V2,
    TaskConversationWireStep,
    TaskFinalAnswerV2,
    TaskLegacyUnderstandingV2,
    TaskUnderstandingV2,
    decode_understanding_v2,
    json_step,
    native_enabled,
    native_step,
    native_tool_specs,
    task_context_enabled,
)


def sample():
    context = proposal('一个人住', 'needs')
    context['goals'].append(proposal('请帮我找两个房间', requested_count=2)['goals'][0])
    return {'task_context': context, 'changes': {'occupants': 1, 'budget_ceiling_sgd': 1500}}


MESSAGE = '一个人住，预算最多1500，请帮我找两个房间。'


def test_actual_json_object_profile_keeps_only_explicit_compact_schema_and_one_generation(monkeypatch):
    endpoint = ModelEndpoint(provider_type='openai_compatible', base_url='https://fixture.invalid/v1',
        model='fixture', api_key='', api_key_env=None,
        capabilities={'chatgpt_plan': True, 'json_schema': False, 'json_object': True})
    release = SimpleNamespace(primary=endpoint, policy={'conversation_task_context_version': TASK_CONTEXT_VERSION_V2})
    assert not native_enabled(release)
    assert task_context_enabled(release)
    schema = TaskUnderstandingV2.model_json_schema()
    assert 'SearchHomes' not in schema['$defs'] and 'CompareCommutes' not in schema['$defs']
    assert len(json.dumps(schema)) < len(json.dumps(TaskConversationWireStep.model_json_schema()))
    calls = []
    observed = GenerationResult(content=json.dumps(sample(), ensure_ascii=False), model='fixture',
        usage=GenerationUsage(input_tokens=31, output_tokens=42, total_tokens=73))
    def generate(self, selected, **kwargs):
        assert selected is endpoint
        calls.append(kwargs)
        return observed
    monkeypatch.setattr(OpenAICompatibleAdapter, '_generate', generate)
    messages = [{'role': 'user', 'content': json.dumps({'message': MESSAGE, 'response_schema': schema})}]
    value, result = OpenAICompatibleAdapter().generate_structured(endpoint, messages=messages,
        response_model=TaskUnderstandingV2, schema_name='rental_task_understanding_v2', temperature=0,
        max_output_tokens=800, timeout_seconds=10)
    decoded = json_step(SimpleNamespace(value=value, generation=result), message=MESSAGE,
        preference_state=PreferenceState(), task_context=TASK_CONTEXT_VERSION_V2)
    assert len(calls) == 1 and calls[0]['response_format'] == {'type': 'json_object'}
    from api.llm.structured_messages import prepare_structured_request
    compiled, _ = prepare_structured_request(endpoint, messages=messages,
        response_model=TaskUnderstandingV2, schema_name='rental_task_understanding_v2')
    assert calls[0]['messages'] == compiled and calls[0]['max_output_tokens'] == 800
    assert result.usage.total_tokens == 73
    assert len(decoded.purpose.goals) == 2 and decoded.purpose.goals[1].requested_count == 2
    assert len(decoded.calls) == 1 and decoded.calls[0].tool == 'preferences.propose'
    assert {o.f.value for o in decoded.calls[0].operations} >= {'household.occupants', 'budget.max_monthly_sgd'}
    assert decoded.draft is None  # never fabricate an empty/complete answer


def test_v2_goal_only_understanding_returns_no_fake_executable_call_or_answer():
    decoded = decode_understanding_v2(TaskUnderstandingV2(task_context=proposal('请帮我找两个房间')),
        message='请帮我找两个房间')
    assert decoded.calls == () and decoded.draft is None and decoded.purpose is not None
    empty = decode_understanding_v2(TaskUnderstandingV2(), message=MESSAGE)
    assert empty.purpose is None and empty.calls == ()  # server must reject missing first purpose


def test_native_qualified_v2_uses_same_compact_codec_without_changing_v1():
    specs = native_tool_specs(allow_commute=True, task_context=TASK_CONTEXT_VERSION_V2)
    assert [s['function']['name'] for s in specs] == ['understand_task']
    assert [s['function']['name'] for s in native_tool_specs(final_only=True, task_context=TASK_CONTEXT_VERSION_V2)] == ['respond']
    old = native_tool_specs(allow_commute=True, task_context=True)
    assert len(old) == 8
    assert old[0]['function']['parameters']['properties']['task_context']['properties']['version']['const'] == 'rental-task-context-v1'
    decoded, raw, ids = native_step(generation([('understand_task', sample())]), message=MESSAGE,
        preference_state=PreferenceState(), task_context=TASK_CONTEXT_VERSION_V2)
    assert ids == ['call-0'] and len(decoded.calls) == 1
    assert json.loads(raw['tool_calls'][0]['function']['arguments']) == sample()
    legacy_schema = native_tool_specs(allow_commute=False, task_context=TASK_CONTEXT_VERSION_V2)[0]['function']['parameters']
    assert 'journey' not in legacy_schema['properties']
    with pytest.raises(ValidationError):
        TaskLegacyUnderstandingV2.model_validate({'journey': {'tool': 'journey.plan'}})


@pytest.mark.parametrize('bad', [
    [('search_listings', {})], [('understand_task', sample()), ('respond', {'reply': 'done'})],
    [('understand_task', {'task_context': proposal('不存在的句子')})],
    [('understand_task', {'task_context': proposal('一个人住', 'needs', span=[0, 4])})],
])
def test_v2_native_rejection_preserves_visible_generation_and_usage(bad):
    original = generation(bad)
    with pytest.raises(LLMRuntimeError) as error:
        native_step(original, message=MESSAGE, task_context=TASK_CONTEXT_VERSION_V2)
    assert error.value.generation is original
    assert error.value.validation_issues


def test_exact_binding_rejection_retains_structured_path_not_generic_action_error():
    value = TaskUnderstandingV2(task_context=proposal('未出现', 'needs'))
    original = GenerationResult(content=value.model_dump_json(), model='fixture', usage=GenerationUsage(total_tokens=73))
    with pytest.raises(LLMRuntimeError) as error:
        json_step(SimpleNamespace(value=value, generation=original), message=MESSAGE, task_context=TASK_CONTEXT_VERSION_V2)
    assert error.value.validation_issues == ({'path': 'task_context.goals.0.quote', 'reason': 'TASK.PURPOSE_QUOTE_NOT_FOUND'},)
    assert error.value.generation.usage.total_tokens == 73


def test_final_v2_answer_is_existing_evidence_contract_not_canonical_span_input():
    value = TaskFinalAnswerV2(reply='还需确认实际来源。', task_context=proposal('一个人住', 'needs'))
    decoded = decode_understanding_v2(value, message=MESSAGE)
    assert decoded.draft.reply == value.reply and decoded.calls == ()
    assert 'task_context' not in decoded.draft.model_dump()
    assert task_context_enabled(SimpleNamespace(policy={})) is False
    with pytest.raises(ValueError, match='UNSUPPORTED_PROTOCOL_VERSION'):
        task_context_enabled(SimpleNamespace(policy={'conversation_task_context_version': 'future'}))


@pytest.mark.parametrize('native', [False, True])
def test_rejected_exact_binding_still_exposes_only_mechanical_changes_targets(native):
    from api.services.conversation_transport import rejected_understanding_targets
    bad = {'task_context': proposal('未出现', 'needs'),
        'changes': {'budget_ceiling_sgd': 1200, 'occupants': 2, 'context_clause_indices': [0]}}
    observed = generation([('understand_task', bad)]) if native else GenerationResult(
        content=json.dumps(bad), model='fixture', usage=GenerationUsage(total_tokens=73))
    assert {t.field for t in rejected_understanding_targets(observed)} == {
        'budget.max_monthly_sgd', 'household.occupants', 'notes'}
    assert all(not hasattr(t, 'value') for t in rejected_understanding_targets(observed))
    assert rejected_understanding_targets(None) == ()
    unavailable = GenerationResult(content='unavailable truncated prose', model='fixture', usage=GenerationUsage())
    assert rejected_understanding_targets(unavailable) == ()


def test_original_A1_two_room_question_survives_same_call_needs_and_compatible_addition():
    from test_task_purpose_v2_binding import accept, state
    message = ('我是马来西亚女生，一个人住，在SMU附近做办公室工作，持EP。想租独用普通房，月租最多1100新币，'
        '这个上限只指房租，水电和其他费用另列，不知道就说不知道。我不抽烟、不养宠物，不需要煮饭。'
        '通勤方便优先，但没有硬性分钟上限；请用2026年11月2日早上8点从住处出发、去SMU的公共交通作参考，'
        '不是倒推到达时间。能帮我找两个不同的房间选择吗？')
    context = proposal('一个人住', 'needs')
    context['goals'].append(proposal('能帮我找两个不同的房间选择吗？', requested_count=2)['goals'][0])
    value = TaskUnderstandingV2(task_context=context, changes={'occupants': 1, 'budget_ceiling_sgd': 1100})
    decoded = decode_understanding_v2(value, message=message, preference_state=PreferenceState())
    current = state()
    both = accept(current, decoded.purpose, message).request_actions(decoded.calls)
    assert len(both.purpose.goals) == 2 and both.purpose.goals[1].requested_count == 2
    first = decoded.purpose.model_copy(update={'goals': decoded.purpose.goals[:1]})
    saved = accept(current, first, message).request_actions(decoded.calls)
    extended = accept(saved, decoded.purpose, message).request_actions(decoded.calls)
    assert extended.purpose == both.purpose and len(extended.proposed_actions) == 1
    assert first.goals[0].kind == 'needs' and extended.completion == ()


def test_wrong_protocol_model_is_malformed_not_internal_exception():
    from api.services.conversation_transport import TaskFinalAnswer
    value = TaskFinalAnswer(reply='v1未升级')
    observed = GenerationResult(content=value.model_dump_json(), model='fixture', usage=GenerationUsage(total_tokens=1))
    with pytest.raises(LLMRuntimeError):
        json_step(SimpleNamespace(value=value, generation=observed), message=MESSAGE, task_context=TASK_CONTEXT_VERSION_V2)

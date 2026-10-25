import json

import httpx
import pytest
from test_llm_adapter_contract import endpoint

from api.domain.conversation_agent import ConversationContext, UpdatePreferences
from api.domain.preferences import PreferenceState
from api.llm.contracts import GenerationResult, GenerationUsage, LLMRuntimeError
from api.llm.openai_compatible import OpenAICompatibleAdapter
from api.services.conversation_tools import ConversationTools
from api.services.conversation_transport import native_step, native_tool_specs


def generation(calls):
    return GenerationResult(content=json.dumps({"role": "assistant", "content": None,
        "tool_calls": [{"id": f"call-{i}", "index": i, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}
            for i, (name, args) in enumerate(calls)]}), model="mock", usage=GenerationUsage())


def test_native_roundtrip_preserves_identity_and_uses_exact_clause_not_paraphrase():
    result = generation([("update_requirements", {"rental_mode": "shared",
        "evidence_clauses": {"rental_mode": 0}})])
    step, wire, ids = native_step(result, message="想找靠近学校的房间，预算最多1500")
    assert ids == ["call-0"]
    assert "index" not in wire["tool_calls"][0]
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message="想找靠近学校的房间，预算最多1500", message_id="this-turn")
    tools.execute(step.calls[0])
    assert tools.state.values[0].evidence_text == "想找靠近学校的房间"
    assert tools.state.values[0].value == "shared"


@pytest.mark.parametrize("calls", [
    [("sql", {"query": "SELECT 1"})],
    [("respond", {"reply": "done"}), ("search_listings", {})],
    [("lookup_place", {"query": "SMU", "tool": "sql"})],
])
def test_unknown_mixed_or_identity_overriding_functions_are_not_executed(calls):
    with pytest.raises(LLMRuntimeError):
        native_step(generation(calls))


def test_native_adapter_accepts_null_content_and_keeps_tool_wire_protocol(monkeypatch):
    captured = {}
    body = json.loads(generation([("lookup_place", {"query": "SMU"})]).content)
    body["reasoning_content"] = "provider-private-reasoning-must-not-be-retained"
    def post(url, **kwargs):
        captured.update(kwargs)
        return httpx.Response(200, json={"model": "mock", "choices": [{"message": body,
            "finish_reason": "tool_calls"}], "usage": {"total_tokens": 20}},
            request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx, "post", post)
    result = OpenAICompatibleAdapter().generate_tools(endpoint("openai"), messages=[],
        tools=native_tool_specs(), max_output_tokens=100, timeout_seconds=1)
    step, _, _ = native_step(result)
    assert step.calls[0].query == "SMU"
    assert "reasoning_content" not in result.content
    assert "tools" in captured["json"] and "response_format" not in captured["json"]
    assert captured["json"]["parallel_tool_calls"] is False


def test_out_of_range_source_reference_is_rejected_without_staging():
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
                              message="预算最多1500", message_id="current")
    with pytest.raises(ValueError, match="CLAUSE_REFERENCE_OUT_OF_RANGE"):
        tools.execute(UpdatePreferences(tool="preferences.propose", operations=[
            {"f": "budget.max_monthly_sgd", "v": 1500, "s": "hard", "c": 8}]))
    assert not tools.state.values


def test_native_schema_is_business_shaped_not_a_database_patch_language():
    schema = next(s['function']['parameters'] for s in native_tool_specs()
                  if s['function']['name'] == 'update_requirements')
    properties = schema['properties']
    assert {'occupants', 'rental_mode', 'budget_ceiling_sgd', 'move_in_month'} <= set(properties)
    assert 'operations' not in properties
    step, _, _ = native_step(generation([('update_requirements', {'occupants': 2})]), message='我们两人')
    assert step.calls[0].operations[0].f.value == 'household.occupants'
    assert step.calls[0].operations[0].v == 2


def test_native_invalid_type_returns_specific_diagnostics_for_correction():
    with pytest.raises(LLMRuntimeError) as error:
        native_step(generation([('update_requirements', {'occupants': 'two'})]), message='two people')
    assert error.value.validation_issues[0]['path'] == 'occupants'
    assert error.value.validation_issues[0]['reason'] == 'invalid_type'


def test_runtime_sends_one_leading_policy_message_and_preserves_tool_response_pairing():
    from types import SimpleNamespace

    from api.llm.runtime import AgentRuntime
    captured = {}
    release = SimpleNamespace(primary=endpoint('openai'), prompt=lambda role: 'POLICY',
        policy={'allowed_roles': ['rental_intake'], 'max_output_tokens': 800})
    runtime = AgentRuntime(release)
    def generate_tools(*args, **kwargs):
        captured.update(kwargs)
        return generation([('respond', {'reply': 'NUS is a university.'})])
    runtime.adapter = SimpleNamespace(generate_tools=generate_tools)
    runtime.generate_tools(role='rental_intake', prompt_role='rental_conversation_native',
        tools=native_tool_specs(), messages=[
            {'role': 'system', 'content': 'CONTEXT'}, {'role': 'user', 'content': 'NUS?'},
            {'role': 'assistant', 'content': '', 'tool_calls': [{'id': 'call-x'}]},
            {'role': 'tool', 'tool_call_id': 'call-x', 'content': 'EVIDENCE'},
            {'role': 'system', 'content': 'CORRECTION'}])
    assert [m['role'] for m in captured['messages']] == ['system', 'user', 'assistant', 'tool']
    assert captured['messages'][0]['content'] == 'POLICY\n\nCONTEXT\n\nCORRECTION'
    assert captured['messages'][-1]['tool_call_id'] == 'call-x'


def test_note_clause_reference_retains_exact_user_words_without_fuzzy_repair():
    text = 'I am moving with my partner and a cat. A private room up to 1900, cooking is essential.'
    context = ConversationContext(preferences=PreferenceState())
    tools = ConversationTools(context, message=text, message_id='notes-current')
    tools.execute(UpdatePreferences(tool='preferences.propose', note_clauses=[0]))
    assert next(iter(tools.notes.values())).quote == text.split(',')[0]
    assert next(iter(tools.notes.values())).status == 'unverified'
    with pytest.raises(ValueError, match='NOTE_CLAUSE_REFERENCE_OUT_OF_RANGE'):
        tools.execute(UpdatePreferences(tool='preferences.propose', note_clauses=[10]))


def test_live_grounding_schema_separates_handles_and_listing_ids_without_mutation():
    from uuid import UUID

    from api.domain.conversation_agent import FinalAnswer
    from api.services.conversation_transport import grounding_schema, native_tool_specs
    key=UUID("a1cd0ad1-5d2c-4b77-b5d6-7a6ea84bdf72")
    before=FinalAnswer.model_json_schema()
    closed=grounding_schema(FinalAnswer)
    assert closed["properties"]["citations"]["maxItems"]==0
    assert closed["properties"]["listing_ids"]["maxItems"]==0
    live=grounding_schema(FinalAnswer,sources=("source-2",),listing_ids=(key,))
    assert live["properties"]["citations"]["items"]["enum"]==["source-2"]
    assert live["properties"]["listing_ids"]["items"]["enum"]==[str(key)]
    assert before==FinalAnswer.model_json_schema()
    specs=native_tool_specs(observed_sources=("source-2",),observed_listing_ids=(key,))
    schema=next(s["function"]["parameters"] for s in specs if s["function"]["name"]=="respond")
    assert schema["properties"]["citations"]["items"]["enum"]==["source-2"]


def test_native_and_json_report_cross_field_argument_error_precisely():
    import json
    from types import SimpleNamespace

    import pytest

    from api.domain.rental_need_changes import ConversationWireStep
    from api.llm.contracts import GenerationResult, GenerationUsage, LLMRuntimeError
    from api.services.conversation_transport import json_step, native_step
    message="Rent a room, convenient transport preferred."
    args={"rental_mode":"shared","soft_fields":["commute_mode"]}
    generation=GenerationResult(content=json.dumps({"tool_calls":[{"id":"call1","function":{"name":"update_requirements","arguments":json.dumps(args)}}]}),model="fixture",usage=GenerationUsage())
    with pytest.raises(LLMRuntimeError) as native:
        native_step(generation,message=message)
    assert native.value.validation_issues==({"path":"soft_fields","reason":"SOFT_FIELDS_REQUIRE_A_VALUE_IN_THIS_DELTA"},)
    generated=SimpleNamespace(value=ConversationWireStep.model_validate({"action":"tools","calls":[{"tool":"preferences.propose",**args}]}),generation=generation)
    with pytest.raises(LLMRuntimeError) as compatible:
        json_step(generated,message=message)
    assert compatible.value.validation_issues==native.value.validation_issues


def test_native_plain_prose_cannot_bypass_the_action_contract():
    result=GenerationResult(content=json.dumps({"role":"assistant","content":"已更新预算，正在搜索。","tool_calls":[]}),model="mock",usage=GenerationUsage())
    with pytest.raises(LLMRuntimeError) as error:
        native_step(result,message="预算最多1500，请开始找房")
    assert error.value.validation_issues==({"path":"native_tool_calls","reason":"typed_response_required"},)


def test_large_discovery_schema_omits_repeated_enum_but_keeps_uuid_contract():
    from uuid import uuid4

    from pydantic import ValidationError

    from api.domain.conversation_agent import FinalAnswer
    from api.services.conversation_transport import grounding_schema
    keys = tuple(uuid4() for _ in range(96))
    schema = grounding_schema(FinalAnswer, sources=("source-1",), listing_ids=keys)
    prop = schema["properties"]["listing_ids"]
    assert "enum" not in prop["items"]
    assert prop["items"]["format"] == "uuid"
    assert schema["properties"]["citations"]["items"]["enum"] == ["source-1"]
    with pytest.raises(ValidationError):
        FinalAnswer.model_validate({"reply": "线索", "listing_ids": ["not-a-uuid"]})

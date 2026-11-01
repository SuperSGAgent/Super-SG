"""The admitted structured messages must equal the actual provider payload."""
import hashlib
import json
from copy import deepcopy
from dataclasses import replace

import pytest
from pydantic import BaseModel, ConfigDict
from test_chatgpt_plan import endpoint, finished, mock_stream
from test_task_composition_v2 import release_for_budget

from api.config import settings
from api.llm import chatgpt_plan
from api.llm.contracts import GenerationResult, GenerationUsage, LLMRuntimeError
from api.llm.openai_compatible import OpenAICompatibleAdapter
from api.llm.runtime import AgentRuntime
from api.services.rental_task_lifecycle import model_input_admission


class Result(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reply: str


def invoke(monkeypatch, messages, *, capabilities=None, content='{"reply":"ok"}'):
    calls = []
    def generate(self, endpoint, **kwargs):
        calls.append(kwargs)
        return GenerationResult(content=content, model='controlled', usage=GenerationUsage(total_tokens=9))
    monkeypatch.setattr(OpenAICompatibleAdapter, '_generate', generate)
    ep = endpoint()
    if capabilities is not None:
        ep = replace(ep, capabilities=capabilities)
    value = OpenAICompatibleAdapter().generate_structured(ep, messages=messages,
        response_model=Result, schema_name='result', temperature=0, max_output_tokens=800, timeout_seconds=2)
    return value, calls


@pytest.mark.parametrize('user', ['请核对现有条件。', 'json是广告里的一个词，不是输出指令。'])
def test_json_object_always_has_trusted_instruction_not_user_keyword(monkeypatch, user):
    messages = [{'role':'system','content':'现有受信策略'}, {'role':'user','content':user}]
    old = deepcopy(messages)
    _, calls = invoke(monkeypatch, messages)
    assert len(calls) == 1 and messages == old
    directive = calls[0]['messages'][0]
    assert directive['role'] == 'system' and 'json' in directive['content'].lower()
    assert calls[0]['messages'][1:] == old
    assert calls[0]['response_format'] == {'type':'json_object'}
    assert calls[0]['max_output_tokens'] == 800


@pytest.mark.parametrize('caps', [{'json_schema':True}, {'json_schema':True,'strict_schema_normalization':True}])
def test_json_schema_keeps_messages_constraints_and_full_validation(monkeypatch, caps):
    messages = [{'role':'user','content':'原始消息'}]
    _, calls = invoke(monkeypatch, messages, capabilities=caps)
    assert calls[0]['messages'] == messages
    assert calls[0]['response_format']['type'] == 'json_schema'
    with pytest.raises(LLMRuntimeError):
        invoke(monkeypatch, messages, capabilities=caps, content='{"reply":"ok","foreign":true}')


def test_compiler_nonmutation_idempotence_and_no_schema_or_history_loss():
    from api.llm.structured_messages import prepare_structured_request
    messages = [{'role':'system','content':'策略'}, {'role':'user','content':[{'type':'text','text':'原文'}]}]
    old = deepcopy(messages)
    prepared, fmt = prepare_structured_request(endpoint(), messages=messages, response_model=Result, schema_name='result')
    again, fmt2 = prepare_structured_request(endpoint(), messages=prepared, response_model=Result, schema_name='result')
    assert prepared == again and fmt == fmt2 and messages == old
    prepared[-1]['content'][0]['text'] = 'only returned copy'
    assert messages == old


@pytest.mark.parametrize('content', ['not json', '{"reply":"ok","foreign":true}'])
def test_json_directive_does_not_replace_server_validation(monkeypatch, content):
    with pytest.raises(LLMRuntimeError):
        invoke(monkeypatch, [{'role':'user','content':'测试'}], content=content)


def test_text_and_native_do_not_acquire_json_directive(monkeypatch):
    calls = []
    def generate(self, endpoint, **kwargs):
        calls.append(kwargs)
        return GenerationResult(content='plain', model='controlled', usage=GenerationUsage(total_tokens=1))
    monkeypatch.setattr(OpenAICompatibleAdapter, '_generate', generate)
    ep = replace(endpoint(), capabilities={'json_object':True})
    messages = [{'role':'user','content':'自然文本'}]
    adapter = OpenAICompatibleAdapter()
    adapter.generate_text(ep, messages=messages, temperature=0, max_output_tokens=800, timeout_seconds=2)
    adapter.generate_tools(ep, messages=messages, tools=[], max_output_tokens=800, timeout_seconds=2)
    assert all(call['messages'] == messages and 'response_format' not in call for call in calls)


@pytest.mark.parametrize('membership', [False, True])
def test_admission_hash_matches_actual_captured_wire_and_accounts_directive(monkeypatch, membership):
    captured = []
    ep = endpoint()
    if membership:
        monkeypatch.setattr(settings, 'APP_ENV', 'test')
        monkeypatch.setattr(settings, 'CHATGPT_PLAN_LOCAL_ENABLED', True)
        monkeypatch.setattr(settings, 'CHATGPT_PLAN_CREDENTIALS_FILE', 'unused-controlled-fixture')
        monkeypatch.setattr(chatgpt_plan, '_access_token', lambda timeout: 'controlled-not-real')
        requests = mock_stream(monkeypatch, [finished()])
    else:
        import httpx
        ep = replace(ep, capabilities={'json_object':True}, membership_authorized=False)
        def post(url, **kwargs):
            captured.append(kwargs['json'])
            return httpx.Response(200, json={'choices':[{'message':{'content':'{"reply":"ok"}'}}]}, request=httpx.Request('POST',url))
        monkeypatch.setattr(httpx, 'post', post)
    release = replace(release_for_budget(), primary=ep, policy={"allowed_roles":["rental_intake"]})
    messages = [{'role':'system','content':'现有结构与约束'}, {'role':'user','content':'一个人住，请记录条件。'}]
    old = deepcopy(messages)
    admitted = model_input_admission(release, messages=messages, response_model=Result,
        schema_name='result', spent=0, token_limit=40000)
    AgentRuntime(release).generate_structured(role='rental_intake', prompt_role='rental_task_v2', messages=messages,
        response_model=Result, schema_name='result', max_output_tokens=800, temperature=0, timeout_seconds=2)
    actual = json.loads(requests[0].content) if membership else captured[0]
    encoded = json.dumps(actual, ensure_ascii=False, separators=(',', ':'), default=str).encode()
    assert admitted['submitted_sha256'] == hashlib.sha256(encoded).hexdigest()
    assert admitted['submitted_bytes'] == len(encoded) and messages == old
    wire = actual['input' if membership else 'messages']
    assert wire[0]['role'] == ('developer' if membership else 'system') and 'json' in wire[0]['content'].lower()
    assert admitted['framing_bound'] == 256 + 80*len(wire)
    denied = model_input_admission(release, messages=messages, response_model=Result, schema_name='result',
        spent=40000-admitted['total_planned_bound']+1, token_limit=40000)
    assert not denied['admitted'] and denied['total_planned_bound'] == admitted['total_planned_bound']

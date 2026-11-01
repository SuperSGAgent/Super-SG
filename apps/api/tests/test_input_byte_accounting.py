import json

import httpx
import pytest

from api.llm.input_byte_accounting import account_input_bytes


def payload(content):
    return {'model': 'existing-qualified-model', 'store': False, 'stream': True,
        'input': [{'role': 'developer', 'content': content}],
        'text': {'format': {'type': 'json_object'}}}


@pytest.mark.parametrize('content', [
    'plain ascii', '中文预算和人数', 'emoji😀与\u2028分隔',
    '{"properties":{"quoted":"内容"}}', '\\n and \\u4e00',
    'actual\nnewline\tand\rcontrol\x00', '"quotes" and \\slashes\\',
])
def test_only_outer_json_escapes_are_excluded(content):
    p = payload(content)
    wire = httpx.Request('POST', 'https://example.invalid/responses', json=p).content
    accounting = account_input_bytes(p, wire)
    expected = len(json.dumps(content, ensure_ascii=False).encode()) - 2 - len(content.encode())
    assert accounting.transport_escape_bytes == expected
    assert accounting.input_bytes == len(wire) - expected
    assert accounting.input_bytes >= len(content.encode())
    assert json.loads(wire)['input'][0]['content'] == content
    assert account_input_bytes(p, wire) == accounting  # No cumulative subtraction.


def test_ascii_encoder_mismatch_cannot_subtract_nonexistent_unicode_escapes():
    p = payload('中文😀')
    wire = json.dumps(p, ensure_ascii=True, separators=(',', ':')).encode()
    a = account_input_bytes(p, wire)
    assert a.input_bytes == len(wire) and a.transport_escape_bytes == 0


@pytest.mark.parametrize('change', [
    {'tools': [{'type': 'function'}]},
    {'text': {'format': {'type': 'json_schema', 'schema': {}}}},
    {'input': [{'role': 'user', 'content': [{'type': 'input_image', 'image_url': 'x'}]}]},
    {'input': [{'role': 'user', 'content': 'text', 'unknown': 'value'}]},
    {'input': [{'role': 'tool', 'content': '"quoted"'}]},
    {'input': [{'role': ['user'], 'content': '"quoted"'}]},
    {'reasoning': {'effort': 'medium', 'unknown': 'value'}},
    {'reasoning': {'effort': ['medium']}},
    {'reasoning': {'effort': 'unknown'}},
    {'input': []}, {'unknown': True},
])
def test_unqualified_shapes_keep_full_wire_bound(change):
    p = {**payload('"text"'), **change}
    wire = httpx.Request('POST', 'https://example.invalid/responses', json=p).content
    a = account_input_bytes(p, wire)
    assert a.input_bytes == len(wire) and a.transport_escape_bytes == 0


def test_all_other_payload_bytes_remain_counted_and_wire_must_match():
    p = payload('"literal"')
    p['reasoning'] = {'effort': 'medium'}
    wire = httpx.Request('POST', 'https://example.invalid/responses', json=p).content
    a = account_input_bytes(p, wire)
    assert a.input_bytes == len(wire) - 2
    changed = {**p, 'model': 'other'}
    assert account_input_bytes(changed, wire).input_bytes == len(wire)


def test_duplicate_messages_each_retain_their_original_content():
    p = payload('"x"')
    p['input'].append(dict(p['input'][0]))
    wire = httpx.Request('POST', 'https://example.invalid/responses', json=p).content
    assert account_input_bytes(p, wire).transport_escape_bytes == 4

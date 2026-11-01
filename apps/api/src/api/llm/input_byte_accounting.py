"""Conservative text-input planning, separate from HTTP JSON escaping.

This is NOT a tokenizer or a provider token count. The complete wire identity
is retained; only a proven outer string encoding overhead can be excluded.
Unknown envelopes retain the previous full-wire planning bound.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class InputByteAccounting:
    method: str
    input_bytes: int
    transport_escape_bytes: int = 0


def account_input_bytes(payload: dict, submitted: bytes) -> InputByteAccounting:
    fallback = InputByteAccounting('submitted_utf8_plus_framing_conservative_v1', len(submitted))
    # Qualify the existing Responses JSON-object text path only. Native tools,
    # JSON-schema formats and other envelope variants keep the legacy bound.
    if (not isinstance(payload, dict)
            or not {'model', 'store', 'stream', 'input'} <= payload.keys()
            or not payload.keys() <= {'model', 'store', 'stream', 'input', 'reasoning', 'text'}
            or payload.get('text') != {'format': {'type': 'json_object'}}
            or not isinstance(payload.get('model'), str)
            or payload.get('store') is not False or payload.get('stream') is not True
            or not isinstance(payload.get('input'), list) or not payload['input']):
        return fallback
    messages = payload['input']
    if any(not isinstance(message, dict) or set(message) != {'role', 'content'}
            or not isinstance(message['role'], str)
            or message['role'] not in {'system', 'developer', 'user', 'assistant'}
            or not isinstance(message['content'], str) for message in messages):
        return fallback
    if 'reasoning' in payload:
        reasoning = payload['reasoning']
        if (not isinstance(reasoning, dict) or set(reasoning) != {'effort'}
                or not isinstance(reasoning['effort'], str)
                or reasoning['effort'] not in {'low', 'medium', 'high', 'xhigh', 'max'}):
            return fallback
    try:
        # Use the installed actual transport encoder without network I/O. A
        # manual ensure_ascii=True calculation would wrongly remove Chinese
        # content bytes which never appeared as outer escapes on this wire.
        encoded = httpx.Request('POST', 'https://example.invalid/responses', json=payload).content
        if encoded != submitted or json.loads(submitted) != payload:
            return fallback
        overhead = 0
        for message in messages:
            content = message['content']
            encoded_content = json.dumps(content, ensure_ascii=False,
                separators=(',', ':'), allow_nan=False).encode('utf-8')
            if json.loads(encoded_content) != content:
                return fallback
            extra = len(encoded_content) - 2 - len(content.encode('utf-8'))
            if extra < 0:
                return fallback
            overhead += extra
        if not 0 <= overhead <= len(submitted):
            return fallback
    except (TypeError, ValueError, UnicodeError):
        return fallback
    return InputByteAccounting('decoded_text_utf8_plus_wire_structure_conservative_v1',
        len(submitted) - overhead, overhead)

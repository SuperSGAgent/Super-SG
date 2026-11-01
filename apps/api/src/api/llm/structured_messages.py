"""Compile structured wire messages before transport and input admission.

The instruction is transport syntax, never rental authority. It is independent
of user text and ephemeral: callers' policy, history and schema stay unchanged.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from pydantic import BaseModel

from api.llm.contracts import LLMErrorCode, LLMRuntimeError, ModelEndpoint

JSON_OBJECT_INSTRUCTION = (
    'Return exactly one valid JSON object matching the supplied response schema. '
    'Do not include Markdown fences or any text outside the JSON object.'
)


def prepare_structured_request(
    endpoint: ModelEndpoint,
    *,
    messages: list[dict[str, Any]],
    response_model: type[BaseModel],
    schema_name: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """One format/message compiler shared by actual adapter and budget preflight.

    JSON-object mode always gets a trusted instruction; a user mentioning JSON
    is not a substitute. Exact leading compiler output is idempotent, while
    every returned message is copied so no historical message can be mutated.
    Native tools and plain text do not use this structured-only boundary.
    """
    prepared = deepcopy(messages)
    if endpoint.capabilities.get('json_schema'):
        schema = response_model.model_json_schema()
        if endpoint.capabilities.get('strict_schema_normalization'):
            from api.llm.structured_schema import strict_schema
            schema = strict_schema(schema)
        return prepared, {'type': 'json_schema', 'json_schema': {
            'name': schema_name, 'strict': True, 'schema': schema}}
    if not endpoint.capabilities.get('json_object', True):
        raise LLMRuntimeError(LLMErrorCode.CAPABILITY_UNSUPPORTED)
    directive = {'role': 'system', 'content': JSON_OBJECT_INSTRUCTION}
    if not prepared or prepared[0] != directive:
        prepared.insert(0, directive)
    return prepared, {'type': 'json_object'}

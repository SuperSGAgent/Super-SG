"""Prompt transport metadata and monotonic diagnostics, never semantic repair."""
from copy import deepcopy
from json import dumps

from api.platform.metrics import timed

__all__ = ["encode_payload", "prompt_schema", "timed"]


def prompt_schema(schema):
    """Remove generated display titles, preserving validation/data keywords."""
    if not isinstance(schema, dict):
        return deepcopy(schema)
    out = {}
    for key, value in schema.items():
        if key == "title":
            continue
        if key in {"properties", "$defs", "patternProperties", "dependentSchemas"}:
            out[key] = {name: prompt_schema(child) for name, child in value.items()}
        elif key in {"items", "additionalProperties", "not", "if", "then", "else", "contains"}:
            out[key] = prompt_schema(value)
        elif key in {"allOf", "anyOf", "oneOf", "prefixItems"}:
            out[key] = [prompt_schema(child) for child in value]
        else:
            out[key] = deepcopy(value)
    return out


def encode_payload(payload, *, compact=False):
    if not compact:
        return dumps(payload, ensure_ascii=False)
    value = payload
    if isinstance(payload, dict) and isinstance(payload.get("response_schema"), dict):
        value = {**payload, "response_schema": prompt_schema(payload["response_schema"])}
    return dumps(value, ensure_ascii=False, separators=(",", ":"))

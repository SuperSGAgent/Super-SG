"""Strict transport is scoped and cannot bypass application/domain validation."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from api.domain.capability_conversation import JourneyWireStep
from api.domain.secondhand import ProductStep
from api.llm.contracts import GenerationResult, GenerationUsage, ModelEndpoint
from api.llm.releases import ResolvedAgentRelease
from api.llm.runtime import AgentRuntime
from api.llm.structured_schema import strict_schema


def nodes(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from nodes(child)


@pytest.mark.parametrize("model", [ProductStep, JourneyWireStep])
def test_all_objects_are_closed_and_fields_required_without_mutating_app_schema(model):
    original = model.model_json_schema()
    schema = strict_schema(original)
    assert original == model.model_json_schema()
    for node in nodes(schema):
        assert "oneOf" not in node and "discriminator" not in node
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
    # Valid application discriminators remain distinct, not arbitrary unions.
    assert "BuyerUpdate" in schema.get("$defs", {}) or model is JourneyWireStep


def test_unsupported_overlapping_union_is_not_silently_weakened():
    with pytest.raises(ValueError, match="NON_DISJOINT"):
        strict_schema({"type": "object", "properties": {"x": {"oneOf": [{"type": "number"}, {"type": "integer"}]}}})


def test_transport_admission_does_not_change_rental_role_or_endpoint_credentials():
    class Result(BaseModel):
        reply: str

    endpoint = ModelEndpoint("openai", "https://api.openai.com/v1", "gpt-test", "", None,
                             {"json_object": True}, membership_authorized=True)
    release = ResolvedAgentRelease(None, "test", "1", endpoint, None,
        {"prompts": {"capability_conversation": "JSON"}},
        {"allowed_roles": ["conversation", "rental_intake"], "capability_structured_output": "json_schema_v1"}, False)
    runtime = AgentRuntime(release)
    seen = []

    def generate(actual, **kwargs):
        seen.append(actual)
        return Result(reply="ok"), GenerationResult('{"reply":"ok"}', "gpt-test", GenerationUsage(total_tokens=1))

    runtime.adapter = SimpleNamespace(generate_structured=generate)
    runtime.generate_structured(role="conversation", prompt_role="capability_conversation",
        messages=[], response_model=Result, schema_name="test")
    assert seen[0].capabilities["json_schema"] is True
    assert seen[0].membership_authorized and seen[0].api_key == endpoint.api_key and seen[0].api_key_env == endpoint.api_key_env
    runtime.generate_structured(role="rental_intake", prompt_role="capability_conversation",
        messages=[], response_model=Result, schema_name="test")
    assert seen[1] is endpoint and "json_schema" not in endpoint.capabilities
    runtime = AgentRuntime(replace(release, policy={**release.policy, "capability_structured_output": "json_object"}))
    assert runtime.response_schema("conversation", Result) == Result.model_json_schema()

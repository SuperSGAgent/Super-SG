import uuid

from pydantic import BaseModel

from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.llm.releases import _resolved
from api.llm.runtime import AgentRuntime
from api.persistence.models import AgentRelease


def test_published_release_uses_immutable_snapshots() -> None:
    source_draft = {
        "provider_type": "openai",
        "base_url": "https://api.openai.com/v1",
        "model": "model-a",
        "api_key_env": None,
        "capabilities": {"json_object": True},
    }
    release = AgentRelease(
        id=uuid.uuid4(),
        name="Rental",
        version=1,
        status="published",
        is_default=True,
        model_profile_snapshot=dict(source_draft),
        fallback_model_profile_snapshot=None,
        behavior_profile_snapshot={
            "name": "Default",
            "version": 1,
            "prompts": {"intent": "frozen prompt"},
        },
        policy_profile_snapshot={
            "name": "Bounded",
            "version": 1,
            "allowed_roles": ["intent"],
            "max_output_tokens": 200,
        },
        evaluation_summary={"qualified": True},
        created_by="admin",
    )
    source_draft["model"] = "broken-edit"
    source_draft["base_url"] = "https://invalid.example"
    resolved = _resolved(release)
    assert resolved.primary.model == "model-a"
    assert resolved.primary.base_url == "https://api.openai.com/v1"
    assert resolved.prompt("intent") == "frozen prompt"


def test_release_policy_does_not_gain_tools_from_model_capability() -> None:
    release = AgentRelease(
        id=uuid.uuid4(),
        name="Rental",
        version=1,
        status="published",
        is_default=True,
        model_profile_snapshot={
            "provider_type": "grok",
            "base_url": "https://api.x.ai/v1",
            "model": "model-b",
            "api_key_env": None,
            "capabilities": {"json_object": True, "tools": True},
        },
        fallback_model_profile_snapshot=None,
        behavior_profile_snapshot={"name": "Default", "version": 1, "prompts": {}},
        policy_profile_snapshot={
            "name": "No tools",
            "version": 1,
            "allowed_roles": ["intent"],
            "max_output_tokens": 200,
        },
        evaluation_summary={"qualified": True},
        created_by="admin",
    )
    resolved = _resolved(release)
    assert "tools" not in resolved.policy
    assert resolved.primary.capabilities["tools"] is True


class Output(BaseModel):
    reply: str


def test_fallback_is_used_only_for_policy_allowed_retryable_failure() -> None:
    release = AgentRelease(
        id=uuid.uuid4(),
        name="Rental",
        version=1,
        status="published",
        is_default=True,
        model_profile_snapshot={
            "provider_type": "openai",
            "base_url": "https://api.openai.com/v1",
            "model": "primary",
            "api_key_env": None,
            "capabilities": {"json_object": True},
        },
        fallback_model_profile_snapshot={
            "provider_type": "grok",
            "base_url": "https://api.x.ai/v1",
            "model": "fallback",
            "api_key_env": None,
            "capabilities": {"json_object": True},
        },
        behavior_profile_snapshot={"name": "Default", "version": 1, "prompts": {}},
        policy_profile_snapshot={
            "name": "Bounded",
            "version": 1,
            "allowed_roles": ["intent"],
            "max_output_tokens": 200,
            "fallback_on": ["LLM.TIMEOUT"],
        },
        evaluation_summary={"qualified": True},
        created_by="admin",
    )
    runtime = AgentRuntime(_resolved(release))

    class Adapter:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def generate_structured(self, endpoint, **_kwargs):
            self.calls.append(endpoint.model)
            if endpoint.model == "primary":
                raise LLMRuntimeError(LLMErrorCode.TIMEOUT, retryable=True)
            return Output(reply="fallback ok"), GenerationResult(
                "{}", "fallback", GenerationUsage()
            )

    adapter = Adapter()
    runtime.adapter = adapter
    result = runtime.generate_structured(
        role="intent", messages=[], response_model=Output, schema_name="output"
    )
    assert result.fallback_used is True
    assert result.value.reply == "fallback ok"
    assert adapter.calls == ["primary", "fallback"]


def test_runtime_can_use_a_versioned_protocol_prompt_under_an_authorized_role() -> None:
    release = AgentRelease(
        id=uuid.uuid4(),
        name="Rental",
        version=1,
        status="published",
        is_default=True,
        model_profile_snapshot={
            "provider_type": "openai",
            "base_url": "https://api.openai.com/v1",
            "model": "primary",
            "api_key_env": None,
            "capabilities": {"json_object": True},
        },
        fallback_model_profile_snapshot=None,
        behavior_profile_snapshot={
            "name": "Default",
            "version": 1,
            "prompts": {
                "rental_intake": "legacy snapshot prompt",
                "preference_patch": "frozen patch protocol",
            },
        },
        policy_profile_snapshot={
            "name": "Bounded",
            "version": 1,
            "allowed_roles": ["rental_intake"],
            "max_output_tokens": 200,
        },
        evaluation_summary={"qualified": True},
        created_by="admin",
    )
    runtime = AgentRuntime(_resolved(release))

    class Adapter:
        def __init__(self) -> None:
            self.messages: list[dict[str, str]] = []

        def generate_structured(self, _endpoint, **kwargs):
            self.messages = kwargs["messages"]
            return Output(reply="ok"), GenerationResult(
                "{}", "primary", GenerationUsage()
            )

    adapter = Adapter()
    runtime.adapter = adapter
    runtime.generate_structured(
        role="rental_intake",
        prompt_role="preference_patch",
        messages=[],
        response_model=Output,
        schema_name="output",
    )

    assert adapter.messages[0] == {
        "role": "system",
        "content": "frozen patch protocol",
    }

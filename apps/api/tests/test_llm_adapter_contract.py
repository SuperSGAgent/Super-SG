import json

import httpx
import pytest
from pydantic import BaseModel, field_validator

from api.llm.contracts import LLMErrorCode, LLMRuntimeError, ModelEndpoint
from api.llm.openai_compatible import OpenAICompatibleAdapter


class Result(BaseModel):
    reply: str


class TypeUnsafeResult(BaseModel):
    value: object

    @field_validator("value")
    @classmethod
    def reject_collection(cls, value: object) -> object:
        if isinstance(value, list):
            raise TypeError("untrusted collection")
        return value


def endpoint(provider_type: str) -> ModelEndpoint:
    return ModelEndpoint(
        provider_type=provider_type,
        base_url="https://api.openai.com/v1"
        if provider_type == "openai"
        else "https://api.x.ai/v1",
        model="qualified-model",
        api_key="server-secret",
        api_key_env="TEST_API_KEY",
        capabilities={"structured_output": True, "json_object": True},
    )


@pytest.mark.parametrize("provider_type", ["openai", "grok"])
def test_two_provider_profiles_use_same_structured_protocol(
    monkeypatch, provider_type: str
) -> None:
    captured: dict[str, object] = {}

    def post(url: str, **kwargs):
        captured.update(url=url, **kwargs)
        return httpx.Response(
            200,
            json={
                "model": "actual-model",
                "choices": [{"message": {"content": json.dumps({"reply": "ok"})}}],
                "usage": {
                    "prompt_tokens": 3,
                    "completion_tokens": 2,
                    "total_tokens": 5,
                },
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", post)
    value, generation = OpenAICompatibleAdapter().generate_structured(
        endpoint(provider_type),
        messages=[{"role": "user", "content": "hello"}],
        response_model=Result,
        schema_name="result",
        temperature=0,
        max_output_tokens=100,
        timeout_seconds=1,
    )
    assert value.reply == "ok"
    assert generation.model == "actual-model"
    assert generation.usage.total_tokens == 5
    assert captured["json"]["response_format"] == {"type": "json_object"}
    assert captured["headers"]["Authorization"] == "Bearer server-secret"


@pytest.mark.parametrize(
    ("status", "code", "retryable"),
    [
        (401, LLMErrorCode.AUTHENTICATION_FAILED, False),
        (429, LLMErrorCode.RATE_LIMITED, True),
        (503, LLMErrorCode.UPSTREAM_FAILED, True),
    ],
)
def test_upstream_errors_are_classified(
    monkeypatch, status: int, code: LLMErrorCode, retryable: bool
) -> None:
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **_kwargs: httpx.Response(
            status, request=httpx.Request("POST", url)
        ),
    )
    with pytest.raises(LLMRuntimeError) as caught:
        OpenAICompatibleAdapter().generate_structured(
            endpoint("openai"),
            messages=[],
            response_model=Result,
            schema_name="result",
            temperature=0,
            max_output_tokens=100,
            timeout_seconds=1,
        )
    assert caught.value.code == code
    assert caught.value.retryable is retryable


def test_malformed_json_has_distinct_error(monkeypatch) -> None:
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **_kwargs: httpx.Response(
            200,
            json={"choices": [{"message": {"content": "not-json"}}]},
            request=httpx.Request("POST", url),
        ),
    )
    with pytest.raises(LLMRuntimeError) as caught:
        OpenAICompatibleAdapter().generate_structured(
            endpoint("openai"),
            messages=[],
            response_model=Result,
            schema_name="result",
            temperature=0,
            max_output_tokens=100,
            timeout_seconds=1,
        )
    assert caught.value.code == LLMErrorCode.MALFORMED_RESPONSE


def test_model_validator_type_error_is_bounded_as_malformed_response(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **_kwargs: httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": json.dumps({"value": ["bad"]})}}
                ]
            },
            request=httpx.Request("POST", url),
        ),
    )
    with pytest.raises(LLMRuntimeError) as caught:
        OpenAICompatibleAdapter().generate_structured(
            endpoint("openai"),
            messages=[],
            response_model=TypeUnsafeResult,
            schema_name="type_unsafe_result",
            temperature=0,
            max_output_tokens=100,
            timeout_seconds=1,
        )
    assert caught.value.code == LLMErrorCode.MALFORMED_RESPONSE

from __future__ import annotations

import json
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
    ModelEndpoint,
)
from api.llm.diagnostics import validation_issues


class OpenAICompatibleAdapter:
    """Narrow adapter for the providers currently supported by Super SG.

    Business code supplies only messages, a result schema and bounded generation
    settings. Provider-specific response formats stay inside this adapter.
    """

    def generate_structured(
        self,
        endpoint: ModelEndpoint,
        *,
        messages: list[dict[str, Any]],
        response_model: type[BaseModel],
        schema_name: str,
        temperature: float,
        max_output_tokens: int,
        timeout_seconds: float,
        reasoning_effort: str | None = None,
    ) -> tuple[BaseModel, GenerationResult]:
        capabilities = endpoint.capabilities
        if capabilities.get("json_schema"):
            schema = response_model.model_json_schema()
            if capabilities.get("strict_schema_normalization"):
                from api.llm.structured_schema import strict_schema
                schema = strict_schema(schema)
            response_format: dict[str, Any] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "strict": True,
                    "schema": schema,
                },
            }
        elif capabilities.get("json_object", True):
            response_format = {"type": "json_object"}
        else:
            raise LLMRuntimeError(LLMErrorCode.CAPABILITY_UNSUPPORTED)
        result = self._generate(
            endpoint,
            messages=messages,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            timeout_seconds=timeout_seconds,
            response_format=response_format,
            reasoning_effort=reasoning_effort,
        )
        try:
            return response_model.model_validate_json(result.content), result
        except ValidationError as exc:
            raise LLMRuntimeError(
                LLMErrorCode.MALFORMED_RESPONSE,
                validation_issues=validation_issues(exc, response_model),
                generation=result,
            ) from exc
        except (TypeError, ValueError) as exc:
            raise LLMRuntimeError(
                LLMErrorCode.MALFORMED_RESPONSE,
                validation_issues=({"path": "$", "reason": "invalid_value"},),
                generation=result,
            ) from exc

    def generate_text(
        self,
        endpoint: ModelEndpoint,
        *,
        messages: list[dict[str, Any]],
        temperature: float,
        max_output_tokens: int,
        timeout_seconds: float,
        reasoning_effort: str | None = None,
    ) -> GenerationResult:
        return self._generate(
            endpoint,
            messages=messages,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            timeout_seconds=timeout_seconds,
            reasoning_effort=reasoning_effort,
        )

    def generate_tools(self, endpoint, *, messages, tools, tool_choice="auto",
                       temperature=0, max_output_tokens=800, timeout_seconds=20,
                       reasoning_effort=None):
        if endpoint.capabilities.get("chatgpt_plan"):
            raise LLMRuntimeError(LLMErrorCode.CAPABILITY_UNSUPPORTED)
        return self._generate(endpoint, messages=messages, tools=tools, tool_choice=tool_choice,
            temperature=temperature, max_output_tokens=max_output_tokens, timeout_seconds=timeout_seconds,
            reasoning_effort=reasoning_effort)

    def _generate(
        self,
        endpoint: ModelEndpoint,
        *,
        messages: list[dict[str, Any]],
        temperature: float,
        max_output_tokens: int,
        timeout_seconds: float,
        response_format: dict[str, Any] | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] = "auto",
        reasoning_effort: str | None = None,
    ) -> GenerationResult:
        from api.llm.model_policy import model_allowed

        if not model_allowed(endpoint.model):
            raise LLMRuntimeError(LLMErrorCode.CAPABILITY_UNSUPPORTED)
        if endpoint.capabilities.get("chatgpt_plan"):
            from api.llm.chatgpt_plan import generate_membership_response

            return generate_membership_response(
                endpoint,
                messages=messages,
                max_output_tokens=max_output_tokens,
                timeout_seconds=timeout_seconds,
                response_format=response_format,
                reasoning_effort=reasoning_effort,
            )
        if not endpoint.base_url or (endpoint.api_key_env and not endpoint.api_key):
            raise LLMRuntimeError(LLMErrorCode.NOT_CONFIGURED)
        payload: dict[str, Any] = {
            "model": endpoint.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_output_tokens,
        }
        if response_format is not None:
            payload["response_format"] = response_format
        if reasoning_effort is not None:
            if endpoint.provider_type != "openai" or reasoning_effort not in {"low", "medium", "high", "xhigh", "max"}:
                raise LLMRuntimeError(LLMErrorCode.CAPABILITY_UNSUPPORTED)
            payload["reasoning_effort"] = reasoning_effort
        if tools is not None:
            payload.update(tools=tools, tool_choice=tool_choice, parallel_tool_calls=False)
        headers = {"Content-Type": "application/json"}
        if endpoint.api_key:
            headers["Authorization"] = f"Bearer {endpoint.api_key}"
        try:
            response = httpx.post(
                f"{endpoint.base_url.rstrip('/')}/chat/completions",
                json=payload,
                headers=headers,
                timeout=timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise LLMRuntimeError(LLMErrorCode.TIMEOUT, retryable=True) from exc
        except httpx.RequestError as exc:
            raise LLMRuntimeError(LLMErrorCode.UPSTREAM_FAILED, retryable=True) from exc
        if response.status_code in {401, 403}:
            raise LLMRuntimeError(LLMErrorCode.AUTHENTICATION_FAILED)
        if response.status_code == 429:
            raise LLMRuntimeError(LLMErrorCode.RATE_LIMITED, retryable=True)
        if response.status_code >= 500:
            raise LLMRuntimeError(LLMErrorCode.UPSTREAM_FAILED, retryable=True)
        if response.status_code >= 400:
            raise LLMRuntimeError(LLMErrorCode.UPSTREAM_FAILED)
        try:
            body = response.json()
            choice = body["choices"][0]
            if not isinstance(choice, dict):
                raise TypeError("invalid choice")
            if choice.get("finish_reason") == "length":
                raise LLMRuntimeError(
                    LLMErrorCode.MALFORMED_RESPONSE,
                    validation_issues=({"path": "$", "reason": "output_truncated"},),
                )
            message = choice.get("message")
            if not isinstance(message, dict):
                raise TypeError("invalid message")
            content = message.get("content")
            if tools is not None:
                message = choice["message"]
                if not message.get("tool_calls") and not (isinstance(content, str) and content.strip()):
                    raise ValueError("empty tool response")
                # Do not retain provider reasoning/private-chain fields.
                content = json.dumps({"role": "assistant", "content": content or "",
                    "tool_calls": message.get("tool_calls") or []}, ensure_ascii=False)
            if not isinstance(content, str) or not content.strip():
                raise ValueError("empty content")
            usage = body.get("usage") or {}
            if not isinstance(usage, dict):
                raise TypeError("invalid usage")
            return GenerationResult(
                content=content,
                model=str(body.get("model") or endpoint.model),
                usage=GenerationUsage(
                    input_tokens=_integer(usage.get("prompt_tokens")),
                    output_tokens=_integer(usage.get("completion_tokens")),
                    total_tokens=_integer(usage.get("total_tokens")),
                ),
                provider_request_id=response.headers.get("x-request-id"),
            )
        except (
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            json.JSONDecodeError,
        ) as exc:
            raise LLMRuntimeError(
                LLMErrorCode.MALFORMED_RESPONSE,
                validation_issues=(
                    {"path": "$", "reason": "invalid_response_envelope"},
                ),
            ) from exc


def _integer(value: object) -> int | None:
    return value if isinstance(value, int) else None

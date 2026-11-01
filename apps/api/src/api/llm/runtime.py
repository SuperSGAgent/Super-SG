from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from pydantic import BaseModel

from api.config import settings
from api.llm.contracts import GenerationResult, LLMRuntimeError
from api.llm.openai_compatible import OpenAICompatibleAdapter
from api.llm.releases import ResolvedAgentRelease


@dataclass(frozen=True)
class StructuredRuntimeResult:
    value: BaseModel
    generation: GenerationResult
    fallback_used: bool


@dataclass(frozen=True)
class TextRuntimeResult:
    generation: GenerationResult
    fallback_used: bool


class AgentRuntime:
    def __init__(self, release: ResolvedAgentRelease):
        self.release = release
        self.adapter = OpenAICompatibleAdapter()

    def response_schema(self, role, response_model):
        schema = response_model.model_json_schema()
        if role == "conversation" and self.release.policy.get("capability_structured_output") == "json_schema_v1":
            from api.llm.structured_schema import strict_schema
            return strict_schema(schema)
        return schema

    def _messages(self, role, messages):
        policy = self.release.prompt(role)
        if role not in {"rental_conversation", "rental_conversation_native", "rental_answer_review", "capability_conversation", "rental_task_v2"}:
            return [{"role": "system", "content": policy}, *messages]
        # A single leading policy/context message is portable across chat
        # templates. Never interleave system messages with native tool replies.
        system = [policy, *(m["content"] for m in messages if m["role"] == "system")]
        return [{"role": "system", "content": "\n\n".join(system)},
                *(m for m in messages if m["role"] != "system")]

    def generate_tools(self, *, role, messages, tools, prompt_role=None, tool_choice="auto",
                       temperature=0, max_output_tokens=None, timeout_seconds=None):
        self._authorize_role(role)
        result = self.adapter.generate_tools(self.release.primary,
            messages=self._messages(prompt_role or role, messages),
            tools=tools, tool_choice=tool_choice, temperature=temperature,
            max_output_tokens=self._output_limit(max_output_tokens),
            timeout_seconds=min(settings.LLM_TIMEOUT_SECONDS, timeout_seconds)
                if timeout_seconds is not None else settings.LLM_TIMEOUT_SECONDS,
            **self._options())
        return TextRuntimeResult(result, False)

    def generate_structured(
        self,
        *,
        role: str,
        messages: list[dict[str, Any]],
        response_model: type[BaseModel],
        schema_name: str,
        prompt_role: str | None = None,
        temperature: float = 0,
        max_output_tokens: int | None = None,
        timeout_seconds: float | None = None,
    ) -> StructuredRuntimeResult:
        self._authorize_role(role)
        limit = self._output_limit(max_output_tokens)
        options = self._options()
        prepared = self._messages(prompt_role or role, messages)
        endpoint = self.release.primary
        if role == "conversation" and self.release.policy.get("capability_structured_output") == "json_schema_v1":
            endpoint = replace(endpoint, capabilities={**endpoint.capabilities,
                "json_schema": True, "strict_schema_normalization": True})
        try:
            value, result = self.adapter.generate_structured(
                endpoint,
                messages=prepared,
                response_model=response_model,
                schema_name=schema_name,
                temperature=temperature,
                max_output_tokens=limit,
                timeout_seconds=min(settings.LLM_TIMEOUT_SECONDS, timeout_seconds) if timeout_seconds is not None else settings.LLM_TIMEOUT_SECONDS,
                **options,
            )
            return StructuredRuntimeResult(value, result, False)
        except LLMRuntimeError as error:
            allowed_fallbacks = set(self.release.policy.get("fallback_on") or [])
            if (
                self.release.primary.capabilities.get("chatgpt_plan")
                or not self.release.fallback
                or not error.retryable
                or error.code.value not in allowed_fallbacks
            ):
                raise
            value, result = self.adapter.generate_structured(
                self.release.fallback,
                messages=prepared,
                response_model=response_model,
                schema_name=schema_name,
                temperature=temperature,
                max_output_tokens=limit,
                timeout_seconds=min(settings.LLM_TIMEOUT_SECONDS, timeout_seconds) if timeout_seconds is not None else settings.LLM_TIMEOUT_SECONDS,
                **options,
            )
            return StructuredRuntimeResult(value, result, True)

    def generate_text(
        self,
        *,
        role: str,
        messages: list[dict[str, Any]],
        temperature: float = 0,
        max_output_tokens: int | None = None,
    ) -> TextRuntimeResult:
        self._authorize_role(role)
        limit = self._output_limit(max_output_tokens)
        prepared = [{"role": "system", "content": self.release.prompt(role)}, *messages]
        try:
            result = self.adapter.generate_text(
                self.release.primary,
                messages=prepared,
                temperature=temperature,
                max_output_tokens=limit,
                timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
                **self._options(),
            )
            return TextRuntimeResult(result, False)
        except LLMRuntimeError as error:
            allowed_fallbacks = set(self.release.policy.get("fallback_on") or [])
            if (
                self.release.primary.capabilities.get("chatgpt_plan")
                or not self.release.fallback
                or not error.retryable
                or error.code.value not in allowed_fallbacks
            ):
                raise
            result = self.adapter.generate_text(
                self.release.fallback,
                messages=prepared,
                temperature=temperature,
                max_output_tokens=limit,
                timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
                **self._options(),
            )
            return TextRuntimeResult(result, True)

    def _options(self):
        return ({"reasoning_effort": self.release.policy["reasoning_effort"]}
                if self.release.policy.get("reasoning_effort") else {})

    def _authorize_role(self, role: str) -> None:
        from api.llm.model_policy import require_allowed_models

        require_allowed_models(self.release)
        allowed_roles = set(self.release.policy.get("allowed_roles") or [])
        if role not in allowed_roles:
            from api.llm.contracts import LLMErrorCode

            raise LLMRuntimeError(LLMErrorCode.CAPABILITY_UNSUPPORTED)

    def _output_limit(self, requested: int | None) -> int:
        return min(
            requested or settings.LLM_MAX_OUTPUT_TOKENS,
            int(
                self.release.policy.get("max_output_tokens")
                or settings.LLM_MAX_OUTPUT_TOKENS
            ),
        )


def http_status_for(error: LLMRuntimeError) -> int:
    from api.llm.contracts import LLMErrorCode

    if error.code in {LLMErrorCode.NOT_CONFIGURED, LLMErrorCode.CAPABILITY_UNSUPPORTED}:
        return 503
    if error.code == LLMErrorCode.AUTHENTICATION_FAILED:
        return 502
    if error.code == LLMErrorCode.RATE_LIMITED:
        return 503
    if error.code == LLMErrorCode.TIMEOUT:
        return 504
    return 502

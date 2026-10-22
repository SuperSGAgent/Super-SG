from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel


class LLMErrorCode(StrEnum):
    NOT_CONFIGURED = "LLM.NOT_CONFIGURED"
    CAPABILITY_UNSUPPORTED = "LLM.CAPABILITY_UNSUPPORTED"
    AUTHENTICATION_FAILED = "LLM.AUTHENTICATION_FAILED"
    RATE_LIMITED = "LLM.RATE_LIMITED"
    TIMEOUT = "LLM.TIMEOUT"
    MALFORMED_RESPONSE = "LLM.MALFORMED_RESPONSE"
    UPSTREAM_FAILED = "LLM.UPSTREAM_FAILED"


class LLMRuntimeError(RuntimeError):
    def __init__(
        self,
        code: LLMErrorCode,
        *,
        retryable: bool = False,
        validation_issues: tuple[dict[str, str], ...] = (),
        generation: GenerationResult | None = None,
    ):
        super().__init__(code.value)
        self.code = code
        self.retryable = retryable
        self.validation_issues = validation_issues
        self.generation = generation


@dataclass(frozen=True)
class ModelEndpoint:
    provider_type: str
    base_url: str
    model: str
    api_key: str
    api_key_env: str | None
    capabilities: dict[str, Any] = field(default_factory=dict)
    membership_authorized: bool = False


@dataclass(frozen=True)
class GenerationUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


@dataclass(frozen=True)
class GenerationResult:
    content: str
    model: str
    usage: GenerationUsage
    provider_request_id: str | None = None


class LLMAdapter(Protocol):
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
    ) -> tuple[BaseModel, GenerationResult]: ...

    def generate_text(
        self,
        endpoint: ModelEndpoint,
        *,
        messages: list[dict[str, Any]],
        temperature: float,
        max_output_tokens: int,
        timeout_seconds: float,
    ) -> GenerationResult: ...

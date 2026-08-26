import json
import os
from dataclasses import dataclass
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from api.config import settings
from api.domain.conversation import ExtractionEnvelope


class ProviderConfigurationError(RuntimeError):
    pass


class ProviderRequestError(RuntimeError):
    pass


class MalformedExtractionError(RuntimeError):
    pass


class ExtractionProvider(Protocol):
    def extract(self, message: str) -> ExtractionEnvelope: ...


@dataclass(frozen=True)
class OpenAICompatibleExtractionProvider:
    model: str
    base_url: str
    api_key: str
    timeout_seconds: float
    max_tokens: int

    def extract(self, message: str) -> ExtractionEnvelope:
        schema = {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "updates": {"type": "object", "additionalProperties": True},
                "ambiguous_fields": {"type": "object", "additionalProperties": {"type": "string"}},
                "invalid_fields": {"type": "object", "additionalProperties": {"type": "string"}},
            },
            "required": ["updates", "ambiguous_fields", "invalid_fields"],
        }
        payload = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": self.max_tokens,
            "messages": [
                {"role": "system", "content": "Extract only explicit rental listing claims from the user message. Return JSON matching the schema. Use monthly_rent_sgd as {amount,currency,period}, floor_area_sqft as {value,unit}. Never infer missing values."},
                {"role": "user", "content": message},
            ],
            "response_format": {"type": "json_schema", "json_schema": {"name": "listing_extraction", "strict": True, "schema": schema}},
        }
        request = Request(
            self.base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                body = json.loads(response.read())
        except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise ProviderRequestError("structured extraction provider request failed") from exc
        try:
            content = body["choices"][0]["message"]["content"]
            envelope = json.loads(content) if isinstance(content, str) else content
            return ExtractionEnvelope.model_validate(envelope)
        except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise MalformedExtractionError("provider returned malformed structured extraction") from exc


def configured_extraction_provider() -> ExtractionProvider:
    provider = settings.LLM_PROVIDER.strip().lower()
    model = settings.LLM_MODEL.strip()
    key_name = settings.LLM_API_KEY_ENV.strip()
    api_key = os.getenv(key_name, "") if key_name else ""
    if provider != "openai_compatible":
        raise ProviderConfigurationError("LLM_PROVIDER must be configured as openai_compatible")
    if not model:
        raise ProviderConfigurationError("LLM_MODEL is required")
    if not settings.LLM_API_BASE_URL.strip():
        raise ProviderConfigurationError("LLM_API_BASE_URL is required")
    if not api_key:
        raise ProviderConfigurationError(f"{key_name or 'LLM_API_KEY_ENV'} must name a configured API key environment variable")
    return OpenAICompatibleExtractionProvider(
        model=model,
        base_url=settings.LLM_API_BASE_URL,
        api_key=api_key,
        timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
        max_tokens=settings.LLM_MAX_OUTPUT_TOKENS,
    )

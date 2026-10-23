import json
import os
from dataclasses import dataclass
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from api.config import settings
from api.domain.conversation import CONVERSATION_FIELDS, ExtractionEnvelope

PROVIDER_FIELD_ALIASES = {
    "location": "property_address",
    "bedroom_count": "bedrooms",
    "furnished": "furnished_status",
}


def _canonicalize_extraction_payload(payload: object) -> object:
    if not isinstance(payload, dict):
        return payload
    normalized = dict(payload)
    for section in ("updates", "ambiguous_fields", "invalid_fields"):
        values = normalized.get(section)
        if not isinstance(values, dict):
            continue
        canonical_values: dict[str, object] = {}
        canonical_sources: dict[str, str] = {}
        for field, value in values.items():
            canonical = PROVIDER_FIELD_ALIASES.get(field, field)
            if canonical in canonical_values and canonical_sources[canonical] != field:
                raise ValueError(f"conflicting provider fields: {field} and {canonical}")
            canonical_values[canonical] = value
            canonical_sources[canonical] = field
        normalized[section] = canonical_values
    return normalized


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
        from api.llm.model_policy import model_allowed

        if not model_allowed(self.model):
            raise ProviderConfigurationError("model disallowed by active GPT-only policy")
        schema = {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "updates": {"type": "object", "additionalProperties": False, "properties": {field: {} for field in CONVERSATION_FIELDS}},
                "ambiguous_fields": {"type": "object", "additionalProperties": False, "properties": {field: {"type": "string"} for field in CONVERSATION_FIELDS}},
                "invalid_fields": {"type": "object", "additionalProperties": False, "properties": {field: {"type": "string"} for field in CONVERSATION_FIELDS}},
            },
            "required": ["updates", "ambiguous_fields", "invalid_fields"],
        }
        payload = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": self.max_tokens,
            "messages": [
                {"role": "system", "content": "Extract only explicit rental listing claims. Use only these exact field names in updates, ambiguous_fields, and invalid_fields: property_address, unit_text, monthly_rent_sgd, bedrooms, bathrooms, floor_area_sqft, furnished_status, availability_date, availability_text, max_occupants, property_type, listing_url, title, description, source, external_listing_id. Never use aliases such as location, bedroom_count, or furnished. Put every explicit, valid claim in updates; use ambiguous_fields only when the user's value is genuinely unclear; use invalid_fields only for an explicit value that is impossible or outside the field's rules. Do not put a valid explicit value in invalid_fields. Return JSON matching the schema. Use monthly_rent_sgd as {amount,currency,period}, floor_area_sqft as {value,unit}. Never infer missing values. Example: for 'Tampines, monthly rent 3200 SGD, two bedrooms, furnished', return {updates:{property_address:'Tampines',monthly_rent_sgd:{amount:3200,currency:'SGD',period:'month'},bedrooms:2,furnished_status:'furnished'},ambiguous_fields:{},invalid_fields:{}}."},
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
            envelope = _canonicalize_extraction_payload(json.loads(content) if isinstance(content, str) else content)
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

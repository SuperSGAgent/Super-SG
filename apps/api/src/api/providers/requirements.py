from __future__ import annotations

import json

from api.domain.matching import RentalRequirement
from api.providers.extraction import (
    MalformedExtractionError,
    OpenAICompatibleExtractionProvider,
)


class RequirementProvider:
    def __init__(self, base: OpenAICompatibleExtractionProvider):
        self.base = base

    def extract(self, message: str) -> tuple[RentalRequirement, ...]:
        schema = {"type": "object", "additionalProperties": False, "properties": {"requirements": {"type": "array", "items": {"type": "object", "additionalProperties": False, "properties": {"name": {"type": "string", "enum": ["max_rent_sgd", "target_rent_sgd", "bedrooms", "bathrooms", "min_floor_area_sqft", "furnished_status", "target_location"]}, "value": {}, "kind": {"type": "string", "enum": ["HARD", "SOFT"]}}, "required": ["name", "value", "kind"]}}}, "required": ["requirements"]}
        payload = {"model": self.base.model, "temperature": 0, "max_tokens": self.base.max_tokens, "messages": [{"role": "system", "content": "Extract only explicit rental search requirements. Use only the exact names max_rent_sgd, target_rent_sgd, bedrooms, bathrooms, min_floor_area_sqft, furnished_status, target_location. Mark must/maximum/minimum as HARD and prefer/best/around as SOFT. Never infer values or commute. Return JSON only."}, {"role": "user", "content": message}], "response_format": {"type": "json_schema", "json_schema": {"name": "rental_requirements", "strict": True, "schema": schema}}}
        from urllib.request import Request, urlopen
        request = Request(self.base.base_url.rstrip("/") + "/chat/completions", data=json.dumps(payload).encode(), headers={"Authorization": f"Bearer {self.base.api_key}", "Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(request, timeout=self.base.timeout_seconds) as response:
                body = json.loads(response.read())
            content = body["choices"][0]["message"]["content"]
            raw = json.loads(content) if isinstance(content, str) else content
            return tuple(RentalRequirement.model_validate(item) for item in raw["requirements"])
        except Exception as exc:
            raise MalformedExtractionError("provider returned malformed rental requirements") from exc

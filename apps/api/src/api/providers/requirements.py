from __future__ import annotations

import json
from typing import Any

from api.domain.requirements import LLMProposalEnvelope
from api.providers.extraction import (
    MalformedExtractionError,
    OpenAICompatibleExtractionProvider,
)

ALIASES = {"location": "target_location", "bedroom_count": "bedrooms", "furnished": "furnished_status", "rent": "monthly_rent_sgd"}


class RequirementProvider:
    def __init__(self, base: OpenAICompatibleExtractionProvider):
        self.base = base

    def extract(self, message: str, turn_id: str, turn_revision: int) -> LLMProposalEnvelope:
        criteria = ["monthly_rent_sgd", "bedrooms", "bathrooms", "floor_area_sqft", "move_in_timing", "target_location", "commute_anchor", "transit_preference", "furnished_status"]
        proposal = {"type": "object", "additionalProperties": False, "properties": {"criterion": {"type": "string", "enum": criteria}, "value": {}, "status": {"type": "string", "enum": ["CONFIRMED", "AMBIGUOUS"]}, "kind": {"type": "string", "enum": ["HARD", "SOFT", "UNSPECIFIED"]}, "action": {"type": "string", "enum": ["SET", "SUPERSEDE", "RESOLVE"]}, "explanation": {"type": "string", "maxLength": 280}}, "required": ["criterion", "value", "status", "kind", "action", "explanation"]}
        schema = {"type": "object", "additionalProperties": False, "properties": {"proposals": {"type": "array", "items": proposal}, "unsupported_claims": {"type": "array", "items": {"type": "object", "additionalProperties": False, "properties": {"name": {"type": "string"}, "explanation": {"type": "string"}}, "required": ["name", "explanation"]}}}, "required": ["proposals", "unsupported_claims"]}
        payload: dict[str, Any] = {"model": self.base.model, "temperature": 0, "max_tokens": self.base.max_tokens, "messages": [{"role": "system", "content": f"Extract only explicit rental search requirements. This turn_id is {turn_id} and revision is {turn_revision}. Use exact criterion names: {', '.join(criteria)}. Use NumericRange objects {{minimum,maximum}} for rent, bedrooms, bathrooms, floor_area_sqft; DateWindow {{earliest,latest}} for move_in_timing; canonical furnishing values furnished/partially_furnished/unfurnished. Mark explicit must/max/min as HARD and prefer/around as SOFT. Do not infer commute or location. For every proposal set action SET and a concise explanation. Return empty unsupported_claims unless the user explicitly asks for an unsupported dimension."}, {"role": "user", "content": message}], "response_format": {"type": "json_schema", "json_schema": {"name": "rental_requirement_proposals", "strict": True, "schema": schema}}}
        from urllib.request import Request, urlopen
        request = Request(self.base.base_url.rstrip("/") + "/chat/completions", data=json.dumps(payload).encode(), headers={"Authorization": f"Bearer {self.base.api_key}", "Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(request, timeout=self.base.timeout_seconds) as response:
                body = json.loads(response.read())
            content = body["choices"][0]["message"]["content"]
            raw = json.loads(content) if isinstance(content, str) else content
            for item in raw.get("proposals", []):
                item["criterion"] = ALIASES.get(item.get("criterion"), item.get("criterion"))
            for item in raw.get("unsupported_claims", []):
                item.update({"source_turn_id": turn_id, "source_turn_revision": turn_revision})
            for item in raw.get("proposals", []):
                item.update({"source_turn_id": turn_id, "source_turn_revision": turn_revision})
            return LLMProposalEnvelope.model_validate({"turn_id": turn_id, "turn_revision": turn_revision, **raw})
        except Exception as exc:
            raise MalformedExtractionError("provider returned malformed rental requirements") from exc

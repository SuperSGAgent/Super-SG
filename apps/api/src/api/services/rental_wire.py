"""Compact model transport -> the unchanged evidence-validated canonical patch.

Only unmanaged built-in releases opt in. No budget increase, no retries, no
managed-release prompt mutation. IDs are injected by the current transaction;
quotes, field types, strength and removals still pass the canonical validator.
"""

from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationError,
    field_validator,
    model_validator,
)

from api.domain.preferences import (
    PreferenceField,
    PreferenceImportance,
    PreferenceOperation,
    PreferenceStrength,
    RentalProfile,
    preference_value_schema,
)
from api.domain.rental_advisor import AdvisorProposal


def compact_value_schema(schema):
    schema["oneOf"] = [
        {
            "properties": {
                "f": {"const": field.value},
                "v": preference_value_schema(field),
                "s": {"enum": ["hard", "soft"]},
                "o": {"const": "set"},
            },
            "required": ["f", "v", "s", "q"],
        }
        for field in PreferenceField
    ] + [
        {
            "properties": {
                "o": {"const": "remove"},
                "v": {"type": "null"},
                "s": {"type": "null"},
            },
            "required": ["o", "f", "q"],
        }
    ]


class CompactValue(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra=compact_value_schema)
    f: PreferenceField
    q: str = Field(min_length=1, max_length=500)
    v: Any = None
    s: PreferenceStrength | None = None
    o: Literal["set", "remove"] = "set"
    i: PreferenceImportance | None = None


class CompactClarification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    f: PreferenceField
    q: str = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=1, max_length=500)


class CompactAcknowledgement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    f: PreferenceField
    q: str = Field(min_length=1, max_length=500)
    status: Literal["flexible", "declined"]


class CompactRentalOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    _transport_issues: tuple[dict[str, str], ...] = PrivateAttr(default=())

    @model_validator(mode="wrap")
    @classmethod
    def salvage_unknown_operation_fields(cls, data, handler):
        cosmetic = isinstance(data, dict) and "reply" in data and (not isinstance(data["reply"], str) or not data["reply"].strip() or len(data["reply"]) > 240)
        if cosmetic:
            safe_reply = data["reply"].strip()[:240] if isinstance(data["reply"], str) else ""
            data = {**data, "reply": safe_reply or "已记下。"}
        try:
            result = handler(data)
            if cosmetic:
                result._transport_issues = ({"path": "reply", "reason": "cosmetic_reply_normalized"},)
            return result
        except ValidationError as exc:
            errors = exc.errors()
            # Do not repair malformed envelopes, identities, types or bounds.
            # Only discard unsupported field names in otherwise valid operations.
            if not isinstance(data, dict) or not all(
                e['type'] == 'enum' and len(e['loc']) == 3
                and e['loc'][0] in {'operations', 'clarifications', 'acknowledgements'} and isinstance(e['loc'][1], int)
                and e['loc'][2] == 'f' for e in errors
            ):
                raise
            indices = {(e['loc'][0], e['loc'][1]) for e in errors}
            repaired = dict(data)
            for collection in {item[0] for item in indices}:
                repaired[collection] = [op for i, op in enumerate(data[collection])
                                        if (collection, i) not in indices]
            recovered = handler(repaired)
            recovered._transport_issues = tuple(
                {'path': f'{collection}.{i}.f', 'reason': 'unsupported_field'}
                for collection, i in sorted(indices)
            )
            return recovered
    reply: str = Field(default="已记下。", min_length=1, max_length=240)
    profile: RentalProfile | None = None
    base_revision: int = Field(ge=0)
    operations: tuple[CompactValue, ...] = Field(default=(), max_length=40)
    clarifications: tuple[CompactClarification, ...] = Field(default=(), max_length=40)
    acknowledgements: tuple[CompactAcknowledgement, ...] = Field(
        default=(), max_length=40
    )
    ready: bool = False
    advisor: AdvisorProposal | None = None

    @field_validator('advisor', mode='wrap')
    @classmethod
    def preserve_preferences_on_invalid_strategy(cls, value, handler):
        try:
            return handler(value)
        except ValidationError:
            rejected = AdvisorProposal(action='advise', advice='defer')
            rejected._validation_failed = True
            return rejected

    def canonical(self, message_id):
        from api.domain.furnishing import furnishing_literal, normalize_furnishing
        from api.domain.rental_candidate_evidence import months
        from api.domain.rental_language import lease_literal
        from api.services.rental_extraction import RentalPatchModelOutput

        operations = []
        for v in self.operations:
            value = v.v
            if (
                v.o == "set"
                and v.f == PreferenceField.LEASE_TERM
                and isinstance(value, str)
            ):
                literal = lease_literal(v.q)
                if literal and months(value) and months(value) == months(literal):
                    value = literal
            if (
                v.o == "set"
                and v.f == PreferenceField.FURNISHING
                and isinstance(value, str)
            ):
                action, literal = furnishing_literal(v.q)
                wire_value = {"fully_furnished": "furnished"}.get(value, value)
                if action == "set" and normalize_furnishing(
                    wire_value
                ) == normalize_furnishing(literal):
                    value = literal
            operations.append(
                {
                    "op": v.o,
                    "field": v.f,
                    "value": value,
                    "strength": v.s,
                    "importance": v.i,
                    "source_message_id": message_id,
                    "evidence_text": v.q,
                }
            )
        from collections import Counter

        from api.llm.diagnostics import validation_issues

        valid, issues, invalid = [], list(self._transport_issues), {}
        repeated = {
            field
            for field, count in Counter(v.f for v in self.operations).items()
            if count > 1
        }
        for index, item in enumerate(operations):
            if item["field"] in repeated:
                invalid[item["field"]] = item["evidence_text"]
                issues.append(
                    {
                        "path": f"patch.operations.{index}",
                        "field": item["field"].value,
                        "reason": "duplicate_field",
                    }
                )
                continue
            try:
                valid.append(PreferenceOperation.model_validate(item))
            except ValidationError as exc:
                invalid[item["field"]] = item["evidence_text"]
                issues.extend(
                    {
                        "path": f"patch.operations.{index}",
                        "field": item["field"].value,
                        "reason": issue["reason"],
                    }
                    for issue in validation_issues(exc, PreferenceOperation)
                )
        clarifications = {
            v.f: {
                "field": v.f,
                "reason": v.reason,
                "source_message_id": message_id,
                "evidence_text": v.q,
            }
            for v in self.clarifications
        }
        for field, quote in invalid.items():
            clarifications[field] = {
                "field": field,
                "reason": "这项条件的结构尚未通过校验，请确认该条件。",
                "source_message_id": message_id,
                "evidence_text": quote,
            }
        conflicts = {v.field for v in valid} & clarifications.keys()
        if conflicts:
            issues.extend(
                {
                    "path": "patch.operations",
                    "field": field.value,
                    "reason": "conflicting_actions",
                }
                for field in sorted(conflicts)
            )
        try:
            from api.domain.preference_reconciliation import reconcile_patch
            from api.domain.preferences import (
                PreferenceAcknowledgement,
                PreferenceClarification,
            )
            patch = reconcile_patch(
                base_revision=self.base_revision, operations=valid,
                clarifications=tuple(PreferenceClarification.model_validate(v) for v in clarifications.values()),
                acknowledgements=tuple(PreferenceAcknowledgement(
                    field=v.f, status=v.status, source_message_id=message_id, evidence_text=v.q
                ) for v in self.acknowledgements),
            )
            output = RentalPatchModelOutput.model_validate(
                {
                    "reply": self.reply,
                    "profile": self.profile,
                    "ready": self.ready,
                    "advisor": self.advisor,
                    "patch": patch,
                }
            )
            output._wire_issues = tuple(issues)
            return output
        except ValidationError as exc:
            from api.llm.contracts import LLMErrorCode, LLMRuntimeError
            from api.llm.diagnostics import validation_issues

            raise LLMRuntimeError(
                LLMErrorCode.MALFORMED_RESPONSE,
                validation_issues=validation_issues(exc, RentalPatchModelOutput),
            ) from exc

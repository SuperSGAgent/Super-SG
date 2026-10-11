from __future__ import annotations

import math
import re
import unicodedata
from datetime import date
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from api.domain.furnishing import furnishing_literal, normalize_furnishing
from api.domain.rental_language import (
    AMBIGUOUS_DURATION,
    DURATION,
    LEASE_DURATION,
    RANGE_OR_MINIMUM,
    commute_minutes,
    lease_literal,
)


class PreferenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PreferenceField(StrEnum):
    BUDGET_MAX_MONTHLY_SGD = "budget.max_monthly_sgd"
    BEDROOMS_MINIMUM = "bedrooms.minimum"
    LOCATION_AREA = "location.area"
    COMMUTE_MAX_MINUTES = "commute.max_minutes"
    MOVE_IN_DATE_RANGE = "move_in.date_range"
    LEASE_TERM = "lease.term"
    PROPERTY_TYPE = "property.type"
    POLICY_PETS = "policy.pets"
    POLICY_COOKING = "policy.cooking"
    POLICY_VISITORS = "policy.visitors"
    RENTAL_MODE = "rental_mode"
    HOUSEHOLD_OCCUPANTS = "household.occupants"
    DESTINATION_SCHOOL = "destination.school"
    DESTINATION_WORKPLACE = "destination.workplace"
    TRANSIT_MRT = "transit.mrt"
    AMENITIES = "amenities"
    FURNISHING = "furnishing"
    PRIORITY = "priority"
    MEDIA_REQUIRED = "media.required"


class PreferenceStrength(StrEnum):
    HARD = "hard"
    SOFT = "soft"


def requirement_clause(message: str, evidence: str) -> str:
    return next(
        (
            part.strip()
            for part in re.split(r"[，,。；;!?！？\n]", message)
            if _normalized(evidence) in _normalized(part)
        ),
        evidence,
    )


def explicit_strength(
    clause: str, *, approximate: bool = False
) -> tuple[PreferenceStrength | None, bool]:
    soft = bool(
        re.search(
            r"最好|优先|尽量|希望|倾向|尽可能|\b(?:prefer|preferably|ideally|hope)\b|would like",
            clause,
            re.IGNORECASE,
        )
    )
    hard = bool(re.search(r"必须|只能|\b(?:must|only)\b", clause, re.IGNORECASE))
    if (
        approximate
        and not hard
        and re.search(
            r"左右|大约|大概|约|\b(?:around|about|approximately)\b",
            clause,
            re.IGNORECASE,
        )
    ):
        soft = True
    return (
        PreferenceStrength.SOFT if soft else PreferenceStrength.HARD if hard else None
    ), soft and hard


class RentalProfile(StrEnum):
    STUDENT = "student"
    PROFESSIONAL = "professional"
    FAMILY = "family"
    GENERAL = "general"


class DateRange(PreferenceModel):
    earliest: date | None = None
    latest: date | None = None

    @model_validator(mode="after")
    def validate_range(self) -> DateRange:
        if self.earliest is None and self.latest is None:
            raise ValueError("date range requires a boundary")
        if self.earliest and self.latest and self.earliest > self.latest:
            raise ValueError("date range earliest exceeds latest")
        return self


def _bounded_text(value: Any, *, maximum: int = 240) -> str:
    if not isinstance(value, str):
        # Pydantic converts ValueError into a bounded validation failure; a
        # TypeError would escape model validation and become an HTTP 500.
        raise ValueError("preference value must be text")  # noqa: TRY004
    cleaned = " ".join(value.split())
    if not cleaned or len(cleaned) > maximum:
        raise ValueError("preference text is blank or too long")
    return cleaned


def validate_preference_value(field: PreferenceField, value: Any) -> Any:
    if field == PreferenceField.BUDGET_MAX_MONTHLY_SGD:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("budget must be numeric")
        if value <= 0 or value > 100_000 or not math.isfinite(value):
            raise ValueError("budget is outside supported bounds")
        return round(float(value), 2)
    if field in {
        PreferenceField.BEDROOMS_MINIMUM,
        PreferenceField.HOUSEHOLD_OCCUPANTS,
    }:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("count must be an integer")
        if value < 1 or value > 20:
            raise ValueError("count is outside supported bounds")
        return value
    if field == PreferenceField.COMMUTE_MAX_MINUTES:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("commute minutes must be numeric")
        if value < 1 or value > 240 or not math.isfinite(value):
            raise ValueError("commute minutes are outside supported bounds")
        return round(float(value), 1)
    if field == PreferenceField.MOVE_IN_DATE_RANGE:
        return DateRange.model_validate(value).model_dump(mode="json")
    if field == PreferenceField.RENTAL_MODE:
        if not isinstance(value, str) or value not in {
            "whole_unit",
            "shared",
            "any",
        }:
            raise ValueError("unsupported rental mode")
        return value
    if field == PreferenceField.PRIORITY:
        if not isinstance(value, str) or value not in {
            "price",
            "comfort",
            "commute",
            "flexible",
        }:
            raise ValueError("unsupported priority")
        return value
    if field == PreferenceField.PROPERTY_TYPE:
        if not isinstance(value, str) or value not in {
            "condominium",
            "apartment",
            "hdb_block",
            "landed",
            "other",
            "any",
        }:
            raise ValueError("unsupported property type")
        return value
    if field == PreferenceField.MEDIA_REQUIRED:
        if not isinstance(value, bool):
            raise ValueError("media requirement must be boolean")
        return value
    return _bounded_text(value)


class PreferenceValue(PreferenceModel):
    field: PreferenceField
    value: Any
    strength: PreferenceStrength
    source_message_id: str = Field(min_length=1, max_length=128)
    evidence_text: str = Field(min_length=1, max_length=500)
    source: Literal["user_message", "legacy_task_snapshot"] = "user_message"

    @model_validator(mode="after")
    def validate_value(self) -> PreferenceValue:
        self.value = validate_preference_value(self.field, self.value)
        return self


class PreferenceClarification(PreferenceModel):
    field: PreferenceField
    reason: str = Field(min_length=1, max_length=280)
    source_message_id: str = Field(min_length=1, max_length=128)
    evidence_text: str = Field(min_length=1, max_length=500)


class PreferenceState(PreferenceModel):
    schema_version: Literal["1"] = "1"
    revision: int = Field(default=0, ge=0)
    profile: RentalProfile = RentalProfile.GENERAL
    values: tuple[PreferenceValue, ...] = ()
    pending_clarifications: tuple[PreferenceClarification, ...] = ()
    migrated_from_legacy: bool = False

    @model_validator(mode="after")
    def unique_fields(self) -> PreferenceState:
        value_fields = [item.field for item in self.values]
        clarification_fields = [item.field for item in self.pending_clarifications]
        if len(value_fields) != len(set(value_fields)):
            raise ValueError("preference fields must be unique")
        if len(clarification_fields) != len(set(clarification_fields)):
            raise ValueError("clarification fields must be unique")
        return self


def preference_value_schema(field: PreferenceField) -> dict[str, Any]:
    """The wire contract mirrors validate_preference_value, including JSON types."""
    if field == PreferenceField.BUDGET_MAX_MONTHLY_SGD:
        return {"type": "number", "exclusiveMinimum": 0, "maximum": 100_000}
    if field in {PreferenceField.BEDROOMS_MINIMUM, PreferenceField.HOUSEHOLD_OCCUPANTS}:
        return {"type": "integer", "minimum": 1, "maximum": 20}
    if field == PreferenceField.COMMUTE_MAX_MINUTES:
        return {"type": "number", "minimum": 1, "maximum": 240}
    if field == PreferenceField.MOVE_IN_DATE_RANGE:
        return DateRange.model_json_schema()
    enums = {
        PreferenceField.RENTAL_MODE: ["whole_unit", "shared", "any"],
        PreferenceField.PRIORITY: ["price", "comfort", "commute", "flexible"],
        PreferenceField.PROPERTY_TYPE: [
            "condominium",
            "apartment",
            "hdb_block",
            "landed",
            "other",
            "any",
        ],
    }
    if field in enums:
        return {"type": "string", "enum": enums[field]}
    if field == PreferenceField.MEDIA_REQUIRED:
        return {"type": "boolean"}
    return {"type": "string", "minLength": 1, "maxLength": 240}


def _operation_schema(schema: dict[str, Any]) -> None:
    # JSON-object providers receive this same schema in their system context.
    # A generic Any value without field-dependent types is insufficient guidance.
    schema["oneOf"] = [
        {
            "properties": {
                "op": {"const": "set"},
                "field": {"const": field.value},
                "value": preference_value_schema(field),
                "strength": {"enum": ["hard", "soft"]},
            },
            "required": ["op", "field", "value", "strength"],
        }
        for field in PreferenceField
    ] + [
        {
            "properties": {
                "op": {"const": "remove"},
                "value": {"type": "null"},
                "strength": {"type": "null"},
            },
            "required": ["op", "field"],
        }
    ]


class PreferenceOperation(PreferenceModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra=_operation_schema)

    op: Literal["set", "remove"]
    field: PreferenceField
    value: Any = None
    strength: PreferenceStrength | None = None
    source_message_id: str = Field(min_length=1, max_length=128)
    evidence_text: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def operation_shape(self) -> PreferenceOperation:
        if self.op == "set":
            if self.strength is None:
                raise ValueError("set requires strength")
            self.value = validate_preference_value(self.field, self.value)
        elif self.value is not None or self.strength is not None:
            raise ValueError("remove cannot include value or strength")
        return self


class PreferencePatch(PreferenceModel):
    schema_version: Literal["1"] = "1"
    base_revision: int = Field(ge=0)
    operations: tuple[PreferenceOperation, ...] = ()
    clarifications: tuple[PreferenceClarification, ...] = ()

    @model_validator(mode="after")
    def one_action_per_field(self) -> PreferencePatch:
        fields = [item.field for item in self.operations]
        if len(fields) != len(set(fields)):
            raise ValueError("patch may operate on each field at most once")
        if set(fields) & {item.field for item in self.clarifications}:
            raise ValueError("a field cannot be changed and clarified in one patch")
        return self


class PreferenceTransition(PreferenceModel):
    state: PreferenceState
    changed: bool


def _normalized(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).lower().split())


def _evidence_is_grounded(evidence: str, user_message: str) -> bool:
    quote = _normalized(evidence)
    return bool(quote) and quote in _normalized(user_message)


_REMOVAL_MARKERS = re.compile(
    r"(?:不要|不需要|不用|取消|删掉|移除|不再|不限|无所谓|随便|都可以|don't|do not|remove|cancel|no longer)",
    re.IGNORECASE,
)

_PROFILE_MARKERS = {
    RentalProfile.STUDENT: re.compile(r"学生|留学生|student", re.IGNORECASE),
    RentalProfile.PROFESSIONAL: re.compile(
        r"上班族|工作|公司|professional|working", re.IGNORECASE
    ),
    RentalProfile.FAMILY: re.compile(r"家庭|一家|孩子|父母|family", re.IGNORECASE),
    RentalProfile.GENERAL: re.compile(r"普通需求|一般需求|general", re.IGNORECASE),
}


class PreferencePatchError(ValueError):
    """Static diagnostics only; never includes evidence or a proposed value."""

    def __init__(
        self,
        message: str,
        *,
        path: str,
        reason: str,
        field: PreferenceField | None = None,
        expected_strength: PreferenceStrength | None = None,
        actual_strength: PreferenceStrength | None = None,
    ):
        super().__init__(message)
        self.issue = {"path": path, "reason": reason}
        if field is not None:
            self.issue["field"] = field.value
        if expected_strength is not None:
            self.issue["expected_strength"] = expected_strength.value
        if actual_strength is not None:
            self.issue["actual_strength"] = actual_strength.value


def apply_preference_patch(
    prior: PreferenceState,
    patch: PreferencePatch,
    *,
    client_message_id: str,
    user_message: str,
    proposed_profile: RentalProfile | None,
) -> PreferenceTransition:
    if patch.base_revision != prior.revision:
        raise PreferencePatchError(
            "stale preference revision",
            path="patch.base_revision",
            reason="stale_revision",
        )
    values = {item.field: item for item in prior.values}
    pending = {item.field: item for item in prior.pending_clarifications}
    changed = False
    for index, operation in enumerate(patch.operations):
        if (
            operation.source_message_id != client_message_id
            or not _evidence_is_grounded(operation.evidence_text, user_message)
        ):
            raise PreferencePatchError(
                "operation evidence is not grounded in the current message",
                path=f"patch.operations.{index}."
                + (
                    "source_message_id"
                    if operation.source_message_id != client_message_id
                    else "evidence_text"
                ),
                reason="wrong_message_id"
                if operation.source_message_id != client_message_id
                else "ungrounded_evidence",
            )
        if operation.op == "set" and operation.field in {
            PreferenceField.LOCATION_AREA,
            PreferenceField.DESTINATION_SCHOOL,
            PreferenceField.DESTINATION_WORKPLACE,
            PreferenceField.FURNISHING,
            PreferenceField.TRANSIT_MRT,
            PreferenceField.COMMUTE_MAX_MINUTES,
            PreferenceField.LEASE_TERM,
        }:
            clause = requirement_clause(user_message, operation.evidence_text)
            strength, conflict = explicit_strength(
                clause,
                approximate=operation.field == PreferenceField.COMMUTE_MAX_MINUTES,
            )
            if conflict or (strength is not None and operation.strength != strength):
                raise PreferencePatchError(
                    "explicit requirement strength disagrees",
                    path=f"patch.operations.{index}.strength",
                    reason="explicit_strength_mismatch",
                    field=operation.field,
                    expected_strength=strength if not conflict else None,
                    actual_strength=operation.strength,
                )
            if operation.field in {
                PreferenceField.COMMUTE_MAX_MINUTES,
                PreferenceField.LEASE_TERM,
            }:
                is_commute = operation.field == PreferenceField.COMMUTE_MAX_MINUTES
                pattern = DURATION if is_commute else LEASE_DURATION
                if pattern.search(clause):
                    literal = (
                        commute_minutes(clause) if is_commute else lease_literal(clause)
                    )
                    ambiguous = AMBIGUOUS_DURATION.search(
                        clause
                    ) or RANGE_OR_MINIMUM.search(clause)
                    if ambiguous or literal is None or operation.value != literal:
                        raise PreferencePatchError(
                            "duration evidence disagrees",
                            path=f"patch.operations.{index}.value",
                            reason="ambiguous_duration"
                            if ambiguous or literal is None
                            else "duration_value_mismatch",
                            field=operation.field,
                        )
            if operation.field == PreferenceField.FURNISHING:
                action, literal = furnishing_literal(clause)
                if action in {"remove", "clarify"} or (
                    action == "set"
                    and normalize_furnishing(str(operation.value))
                    != normalize_furnishing(literal)
                ):
                    raise PreferencePatchError(
                        "furnishing evidence disagrees",
                        path=f"patch.operations.{index}.value",
                        reason="furnishing_evidence_mismatch",
                    )
        pending.pop(operation.field, None)
        if operation.op == "remove":
            if (
                operation.field == PreferenceField.FURNISHING
                and furnishing_literal(
                    requirement_clause(user_message, operation.evidence_text)
                )[0]
                != "remove"
            ):
                raise PreferencePatchError(
                    "furnishing cancellation is ambiguous",
                    path=f"patch.operations.{index}.evidence_text",
                    reason="ambiguous_furnishing_cancellation",
                )
            if not _REMOVAL_MARKERS.search(operation.evidence_text):
                raise PreferencePatchError(
                    "remove requires explicit cancellation evidence",
                    path=f"patch.operations.{index}.evidence_text",
                    reason="missing_cancellation",
                )
            if operation.field in values:
                values.pop(operation.field)
                changed = True
            continue
        item = PreferenceValue(
            field=operation.field,
            value=operation.value,
            strength=operation.strength,
            source_message_id=operation.source_message_id,
            evidence_text=operation.evidence_text,
        )
        if values.get(operation.field) != item:
            values[operation.field] = item
            changed = True
    for index, clarification in enumerate(patch.clarifications):
        if (
            clarification.source_message_id != client_message_id
            or not _evidence_is_grounded(clarification.evidence_text, user_message)
        ):
            raise PreferencePatchError(
                "clarification evidence is not grounded in the current message",
                path=f"patch.clarifications.{index}."
                + (
                    "source_message_id"
                    if clarification.source_message_id != client_message_id
                    else "evidence_text"
                ),
                reason="wrong_message_id"
                if clarification.source_message_id != client_message_id
                else "ungrounded_evidence",
            )
        if pending.get(clarification.field) != clarification:
            pending[clarification.field] = clarification
            changed = True
    profile = prior.profile
    if proposed_profile is not None and proposed_profile != profile:
        if not _PROFILE_MARKERS[proposed_profile].search(user_message):
            raise PreferencePatchError(
                "profile evidence is not grounded in the current message",
                path="profile",
                reason="ungrounded_profile",
            )
        profile = proposed_profile
        changed = True
    return PreferenceTransition(
        state=PreferenceState(
            # Every accepted turn advances the revision, including a no-op or
            # clarification-only turn. This makes the revision a linear turn
            # fence, so two tabs cannot both commit against the same base.
            revision=prior.revision + 1,
            profile=profile,
            values=tuple(sorted(values.values(), key=lambda item: item.field.value)),
            pending_clarifications=tuple(
                sorted(pending.values(), key=lambda item: item.field.value)
            ),
            migrated_from_legacy=prior.migrated_from_legacy,
        ),
        changed=changed,
    )


def empty_preference_state() -> PreferenceState:
    return PreferenceState()

from __future__ import annotations

import math
import re
import unicodedata
from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    model_validator,
)

from api.domain.furnishing import furnishing_literal, normalize_furnishing
from api.domain.rental_language import (
    AMBIGUOUS_DURATION,
    DURATION,
    LEASE_DURATION,
    RANGE_OR_MINIMUM,
    commute_minutes,
    household_counts,
    lease_literal,
)
from api.domain.rental_user_choices import project_user_choices
from api.domain.requirement_semantics import (
    approximate_date,
    assertion_modality,
    bedroom_minimum_literal,
    budget_target_literal,
    flexible_residence,
    frequency_literal,
    frequent_travel_intent,
    household_pet_literal,
    non_residential_reference,
    normalize_public_alternatives,
    normalized_frequency,
    relative_calendar_month,
    requirement_clauses,
    station_reference_not_requirement,
    tenant_has_no_pets,
)


class PreferenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PreferenceField(StrEnum):
    BUDGET_MAX_MONTHLY_SGD = "budget.max_monthly_sgd"
    BUDGET_TARGET_MONTHLY_SGD = "budget.target_monthly_sgd"
    HOUSEHOLD_PETS = "household.pets"
    BEDROOMS_MINIMUM = "bedrooms.minimum"
    BEDROOMS_PREFERRED = "bedrooms.preferred"
    LOCATION_AREA = "location.area"
    COMMUTE_MAX_MINUTES = "commute.max_minutes"
    MOVE_IN_DATE_RANGE = "move_in.date_range"
    LEASE_TERM = "lease.term"
    PROPERTY_TYPE = "property.type"
    POLICY_PETS = "policy.pets"
    POLICY_COOKING = "policy.cooking"
    POLICY_VISITORS = "policy.visitors"
    RENTAL_MODE = "rental_mode"
    RENTAL_PRIVACY = "rental.privacy"
    HOUSEHOLD_OCCUPANTS = "household.occupants"
    DESTINATION_SCHOOL = "destination.school"
    DESTINATION_WORKPLACE = "destination.workplace"
    DESTINATION_FREQUENT = "destination.frequent"
    COMMUTE_FREQUENCY = "commute.frequency"
    TRANSIT_MRT = "transit.mrt"
    AMENITIES = "amenities"
    FURNISHING = "furnishing"
    PRIORITY = "priority"
    MEDIA_REQUIRED = "media.required"
    LANDLORD_RESIDENT_ACCEPTED = "landlord_resident.accepted"
    PRIVATE_BATHROOM_REQUIRED = "private_bathroom.required"
    COOKING_REQUIRED = "cooking.required"
    UTILITIES_INCLUDED_REQUIRED = "utilities_included.required"
    TWO_OCCUPANTS_REQUIRED = "two_occupants.required"
    TWO_OCCUPANT_BUDGET = "budget.two_occupants_max_monthly_sgd"
    COMMUTE_MODE = "commute.mode"
    COMMUTE_TIME_SEMANTICS = "commute.time_semantics"
    COMMUTE_TIME_WINDOW = "commute.time_window"
    COMMUTE_RECURRING_SCHEDULE = "commute.recurring_schedule"


class PreferenceStrength(StrEnum):
    HARD = "hard"
    SOFT = "soft"


class PreferenceImportance(StrEnum):
    PRIMARY = "primary"
    IMPORTANT = "important"
    NICE_TO_HAVE = "nice_to_have"


ROOM_BOOLEAN_FIELDS = {
    PreferenceField.LANDLORD_RESIDENT_ACCEPTED,
    PreferenceField.PRIVATE_BATHROOM_REQUIRED,
    PreferenceField.COOKING_REQUIRED,
    PreferenceField.UTILITIES_INCLUDED_REQUIRED,
    PreferenceField.TWO_OCCUPANTS_REQUIRED,
}


def room_requirement_literal(field: PreferenceField, quote: str) -> bool | None:
    subjects = {
        PreferenceField.LANDLORD_RESIDENT_ACCEPTED: r"屋主|房东|landlord|owner",
        PreferenceField.PRIVATE_BATHROOM_REQUIRED: r"独卫|独立卫生间|独享浴室|private bathroom|ensuite",
        PreferenceField.COOKING_REQUIRED: r"做饭|煮饭|开火|cook",
        PreferenceField.UTILITIES_INCLUDED_REQUIRED: r"水电|utilities|all.inclusive",
        PreferenceField.TWO_OCCUPANTS_REQUIRED: r"两人|双人|两个人|two people|two occupants",
    }
    if re.search(
        r"不确定|在考虑|还没决定|是否|要不要|能不能|可不可以|吗|么|maybe|unsure|not sure|whether|[?？]|^\s*(?:does|is|are|can|could)\b",
        quote,
        re.IGNORECASE,
    ):
        return None
    if not re.search(subjects[field], quote, re.IGNORECASE):
        return None
    if field == PreferenceField.LANDLORD_RESIDENT_ACCEPTED:
        if re.search(
            r"没有|不要|不接受|不同住|不和|不与|不跟|不(?:想|希望|愿意|要|能).{0,6}(?:跟|和|与).{0,6}(?:屋主|房东)|无屋主|屋主不住|房东不住|without|no landlord|no owner|not.*live|(?:don't|do not) want to (?:live|stay).{0,12}(?:landlord|owner)",
            quote,
            re.IGNORECASE,
        ):
            return False
        if re.search(
            r"接受|可以|没关系|不介意|accept|okay|fine|don't mind", quote, re.IGNORECASE
        ):
            return True
        return None
    # Both alternatives explicitly accepted is not an affirmative requirement.
    # Keep this before positive/bonus matching; a short quoted substring must not
    # override the complete source clause at the domain validator boundary.
    if field == PreferenceField.UTILITIES_INCLUDED_REQUIRED and re.search(
        r"(?:包.{0,8}(?:或|或者|还是).{0,4}不包|包不包|含不含|whether.{0,20}included|included.{0,12}or not|with or without.{0,20}(?:utilities|bills))",
        quote, re.IGNORECASE,
    ) and re.search(r"都可以|都行|均可|无所谓|不介意|没关系|either|fine|okay|no preference|don't mind", quote, re.IGNORECASE):
        return False
    if re.search(r"加分|有更好|nice.to.have|bonus", quote, re.IGNORECASE):
        return True
    if re.search(
        r"可.{0,2}没有|不需要|不要求|(?:暂)?不保留|不用强求|不强求|可有可无|不必|不是必须|无所谓|也行|not required|no longer (?:required|essential|necessary|mandatory)|not (?:a )?requirement|not mandatory|not essential|optional|don't need",
        quote,
        re.IGNORECASE,
    ):
        return False
    if re.search(r"不要|不允许|禁止|cannot|must not", quote, re.IGNORECASE):
        return None
    return True


class CommuteTimeWindow(PreferenceModel):
    start: AwareDatetime
    end: AwareDatetime | None = None
    timezone: Literal["Asia/Singapore"] = "Asia/Singapore"

    @model_validator(mode="after")
    def ordered(self):
        if self.end is not None and self.end < self.start:
            raise ValueError("commute window end precedes start")
        return self


class CommuteRecurringSchedule(PreferenceModel):
    # ISO weekday numbers, no date invented from an undated user routine.
    weekdays: tuple[StrictInt, ...] = Field(min_length=1, max_length=7)
    local_time: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    timezone: Literal["Asia/Singapore"] = "Asia/Singapore"

    @model_validator(mode="after")
    def valid_days(self):
        if any(type(day) is not int or not 1 <= day <= 7 for day in self.weekdays) or len(set(self.weekdays)) != len(self.weekdays):
            raise ValueError("recurring weekdays must be unique ISO weekdays")
        self.weekdays = tuple(sorted(self.weekdays))
        return self


def requirement_clause(message: str, evidence: str) -> str:
    return next(
        (
            part.strip()
            for part in requirement_clauses(message)
            if _normalized(evidence) in _normalized(part)
        ),
        evidence,
    )


def explicit_strength(
    clause: str, *, approximate: bool = False
) -> tuple[PreferenceStrength | None, bool]:
    modality = assertion_modality(clause, approximate=approximate)
    soft = bool(modality.soft_spans or modality.negated_obligation_spans)
    hard = bool(modality.hard_spans)
    return (
        PreferenceStrength.SOFT if soft else PreferenceStrength.HARD if hard else None
    ), soft and hard


class RentalProfile(StrEnum):
    STUDENT = "student"
    PROFESSIONAL = "professional"
    FAMILY = "family"
    GENERAL = "general"


from api.domain.date_precision import ApproximateMoveIn


class DateRange(PreferenceModel):
    earliest: date | None = None
    latest: date | None = None
    approximate: ApproximateMoveIn | None = None

    @model_validator(mode="after")
    def validate_range(self) -> DateRange:
        if self.earliest is None and self.latest is None and self.approximate is None:
            raise ValueError("date range requires a boundary")
        if self.approximate is not None and (self.earliest is not None or self.latest is not None):
            raise ValueError("approximate date cannot invent precise bounds")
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
    if field in {
        PreferenceField.BUDGET_MAX_MONTHLY_SGD,
        PreferenceField.BUDGET_TARGET_MONTHLY_SGD,
        PreferenceField.TWO_OCCUPANT_BUDGET,
    }:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("budget must be numeric")
        if value <= 0 or value > 100_000 or not math.isfinite(value):
            raise ValueError("budget is outside supported bounds")
        return round(float(value), 2)
    if field in {
        PreferenceField.BEDROOMS_MINIMUM,
        PreferenceField.BEDROOMS_PREFERRED,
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
        result = DateRange.model_validate(value).model_dump(mode="json")
        if result["approximate"] is None:
            result.pop("approximate")  # Keep the existing exact-date JSON shape.
        return result
    if field == PreferenceField.RENTAL_MODE:
        if not isinstance(value, str) or value not in {
            "whole_unit",
            "shared",
            "any",
        }:
            raise ValueError("unsupported rental mode")
        return value
    if field == PreferenceField.RENTAL_PRIVACY:
        if not isinstance(value, str) or value not in {
            "private_room",
            "shared_room",
            "bedspace",
            "any",
        }:
            raise ValueError("unsupported rental privacy")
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
        allowed = {"condominium", "apartment", "hdb_block", "landed", "other", "any"}
        if isinstance(value, list):
            if (
                not 1 <= len(value) <= 5
                or any(
                    not isinstance(v, str) or v not in allowed - {"any"} for v in value
                )
                or len(set(value)) != len(value)
            ):
                raise ValueError("unsupported property types")
            return value
        if not isinstance(value, str) or value not in allowed:
            raise ValueError("unsupported property type")
        return value
    if field == PreferenceField.COMMUTE_MODE:
        if value not in ("public_transport", "walk", "drive", "cycle"):
            raise ValueError("unsupported commute mode")
        return value
    if field == PreferenceField.COMMUTE_TIME_SEMANTICS:
        if value not in ("depart_at", "arrive_by"):
            raise ValueError("unsupported time semantics")
        return value
    if field == PreferenceField.COMMUTE_TIME_WINDOW:
        return CommuteTimeWindow.model_validate(value).model_dump(mode="json")
    if field == PreferenceField.COMMUTE_RECURRING_SCHEDULE:
        return CommuteRecurringSchedule.model_validate(value).model_dump(mode="json")
    if field == PreferenceField.MEDIA_REQUIRED or field in ROOM_BOOLEAN_FIELDS:
        if not isinstance(value, bool):
            raise ValueError("media requirement must be boolean")
        return value
    return _bounded_text(value)


class MemoryOrigin(PreferenceModel):
    profile_revision: int = Field(ge=1)
    source_task_id: str = Field(min_length=36, max_length=36)


class PreferenceValue(PreferenceModel):
    field: PreferenceField
    value: Any
    strength: PreferenceStrength
    source_message_id: str = Field(min_length=1, max_length=128)
    evidence_text: str = Field(min_length=1, max_length=500)
    source: Literal["user_message", "legacy_task_snapshot", "confirmed_memory"] = (
        "user_message"
    )
    memory_origin: MemoryOrigin | None = None
    importance: PreferenceImportance = PreferenceImportance.IMPORTANT
    importance_source_message_id: str | None = None
    importance_evidence_text: str | None = None
    updated_at: AwareDatetime | None = None
    task_revision: int | None = Field(default=None, ge=0)
    evidence_span: tuple[int, int] | None = None

    @model_validator(mode="after")
    def validate_value(self) -> PreferenceValue:
        self.value = validate_preference_value(self.field, self.value)
        if self.field == PreferenceField.BEDROOMS_PREFERRED and self.strength != PreferenceStrength.SOFT:
            raise ValueError("preferred bedroom count is a bonus, not a hard minimum")
        return self


class PreferenceClarification(PreferenceModel):
    field: PreferenceField
    reason: str = Field(min_length=1, max_length=280)
    source_message_id: str = Field(min_length=1, max_length=128)
    evidence_text: str = Field(min_length=1, max_length=500)


class PreferenceAcknowledgement(PreferenceModel):
    field: PreferenceField
    status: Literal["flexible", "declined"]
    source_message_id: str = Field(min_length=1, max_length=128)
    evidence_text: str = Field(min_length=1, max_length=500)


class AskedQuestion(PreferenceModel):
    field: PreferenceField
    context_signature: str = Field(min_length=64, max_length=64)


class ListingFeedbackNote(PreferenceModel):
    listing_id: UUID
    disposition: Literal["liked", "rejected"]
    source_title: str = Field(max_length=400)
    reason: str | None = Field(default=None, max_length=280)


class ListingFeedbackContext(PreferenceModel):
    revision: int = Field(default=0, ge=0)
    rejected_listing_ids: tuple[UUID, ...] = Field(default=(), max_length=200)
    liked_listing_ids: tuple[UUID, ...] = Field(default=(), max_length=200)
    notes: tuple[ListingFeedbackNote, ...] = Field(default=(), max_length=200)

    @model_validator(mode="after")
    def unique_ids(self):
        if len(set(self.rejected_listing_ids)) != len(self.rejected_listing_ids):
            raise ValueError("duplicate rejected listing")
        if len(set(self.liked_listing_ids)) != len(self.liked_listing_ids):
            raise ValueError("duplicate liked listing")
        if set(self.liked_listing_ids) & set(self.rejected_listing_ids):
            raise ValueError("a listing cannot be both liked and rejected")
        if len({n.listing_id for n in self.notes}) != len(self.notes):
            raise ValueError("duplicate feedback note")
        return self


class ConsultationContext(PreferenceModel):
    listing_feedback: ListingFeedbackContext = Field(default_factory=ListingFeedbackContext)
    acknowledgements: tuple[PreferenceAcknowledgement, ...] = ()
    policy_version: str = "advisor-policy-v1"
    last_action: (
        Literal[
            "ask", "confirm", "advise", "recommend", "preview", "no_suitable_candidates"
        ]
        | None
    ) = None
    last_question_fields: tuple[PreferenceField, ...] = ()
    question_history: tuple[AskedQuestion, ...] = Field(default=(), max_length=20)


class PreferenceState(PreferenceModel):
    schema_version: Literal["1"] = "1"
    revision: int = Field(default=0, ge=0)
    profile: RentalProfile = RentalProfile.GENERAL
    values: tuple[PreferenceValue, ...] = ()
    pending_clarifications: tuple[PreferenceClarification, ...] = ()
    migrated_from_legacy: bool = False
    consultation: ConsultationContext = Field(default_factory=ConsultationContext)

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
    if field in {
        PreferenceField.BUDGET_MAX_MONTHLY_SGD,
        PreferenceField.BUDGET_TARGET_MONTHLY_SGD,
        PreferenceField.TWO_OCCUPANT_BUDGET,
    }:
        return {"type": "number", "exclusiveMinimum": 0, "maximum": 100_000}
    if field in {PreferenceField.BEDROOMS_MINIMUM, PreferenceField.BEDROOMS_PREFERRED, PreferenceField.HOUSEHOLD_OCCUPANTS}:
        return {"type": "integer", "minimum": 1, "maximum": 20}
    if field == PreferenceField.COMMUTE_MAX_MINUTES:
        return {"type": "number", "minimum": 1, "maximum": 240}
    if field == PreferenceField.MOVE_IN_DATE_RANGE:
        schema = DateRange.model_json_schema()
        definitions = schema.pop("$defs", {})
        def inline(value):
            if isinstance(value, dict):
                if "$ref" in value:
                    return inline(definitions[value["$ref"].split("/")[-1]])
                return {key:inline(item) for key,item in value.items()}
            if isinstance(value,list):
                return [inline(item) for item in value]
            return value
        return inline(schema)
    if field == PreferenceField.COMMUTE_TIME_WINDOW:
        return CommuteTimeWindow.model_json_schema()
    if field == PreferenceField.COMMUTE_RECURRING_SCHEDULE:
        return CommuteRecurringSchedule.model_json_schema()
    enums = {
        PreferenceField.RENTAL_MODE: ["whole_unit", "shared", "any"],
        PreferenceField.RENTAL_PRIVACY: [
            "private_room",
            "shared_room",
            "bedspace",
            "any",
        ],
        PreferenceField.PRIORITY: ["price", "comfort", "commute", "flexible"],
        PreferenceField.COMMUTE_MODE: ["public_transport", "walk", "drive", "cycle"],
        PreferenceField.COMMUTE_TIME_SEMANTICS: ["depart_at", "arrive_by"],
        PreferenceField.PROPERTY_TYPE: [
            "condominium",
            "apartment",
            "hdb_block",
            "landed",
            "other",
            "any",
        ],
    }
    if field == PreferenceField.PROPERTY_TYPE:
        return {
            "anyOf": [
                {"type": "string", "enum": enums[field]},
                {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "enum": [v for v in enums[field] if v != "any"],
                    },
                    "minItems": 1,
                    "maxItems": 5,
                    "uniqueItems": True,
                },
            ]
        }
    if field in enums:
        return {"type": "string", "enum": enums[field]}
    if field == PreferenceField.MEDIA_REQUIRED or field in ROOM_BOOLEAN_FIELDS:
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
    importance: PreferenceImportance | None = None

    @model_validator(mode="after")
    def operation_shape(self) -> PreferenceOperation:
        if self.op == "set":
            if self.strength is None:
                raise ValueError("set requires strength")
            self.value = validate_preference_value(self.field, self.value)
        elif (
            self.value is not None
            or self.strength is not None
            or self.importance is not None
        ):
            raise ValueError("remove cannot include value or strength")
        return self


class PreferencePatch(PreferenceModel):
    schema_version: Literal["1"] = "1"
    base_revision: int = Field(ge=0)
    acknowledgements: tuple[PreferenceAcknowledgement, ...] = ()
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


def evidence_span(quote: str, message: str) -> tuple[int, int] | None:
    start = message.find(quote)
    if start >= 0:
        return start, start + len(quote)
    chars, offsets = [], []
    for index, original in enumerate(message):
        for char in unicodedata.normalize("NFKC", original).lower():
            if char.isspace():
                if not chars or chars[-1] == " ":
                    continue
                char = " "
            chars.append(char)
            offsets.append(index)
    needle = _normalized(quote)
    start = "".join(chars).find(needle)
    if start < 0 or not needle:
        return None
    span = offsets[start], offsets[start + len(needle) - 1] + 1
    return span if _normalized(message[span[0] : span[1]]) == needle else None


_REMOVAL_MARKERS = re.compile(
    r"(?:不要|不需要|不用|取消|删掉|移除|(?:暂)?不保留|不再|不限|无所谓|随便|都可以|灵活|flexible|don't|do not|remove|cancel|no longer)",
    re.IGNORECASE,
)

def _rental_profile_assertion(profile, clause, *, implicit_subject=False):
    """Bind a status predicate to self/explicit renter, not another person."""
    text = clause.strip()
    uncertain = r"可能|也许|或许|大概|似乎|好像|貌似|假如|假装|冒充|扮演|不确定|未确定|听说|据说|曾经|以前|之前|曾是|\b(?:maybe|perhaps|possibly|might|was|were|used to|not sure|think)\b"
    if re.search(uncertain, text, re.IGNORECASE):
        return False
    if profile == RentalProfile.GENERAL:
        return bool(re.fullmatch(r"(?:(?:我的|我们)(?:是)?|(?:按|就按))?(?:普通需求|一般需求|general)", text, re.IGNORECASE))
    actor = r"(?:我(?:们)?|本人|(?:实际)?(?:入住人|入住者|租住人|租客))"
    current = r"(?:(?:现在|目前|实际|确实|仍然|还|已经|白天|平时|工作日)\s*)*"
    assertion = re.fullmatch(actor + current + r"(?:是|为)\s*(?P<status>.+)", text)
    english = re.fullmatch(r"(?:I am|I'm|we are|we're|the (?:actual )?(?:renter|occupant) is)\s+(?P<status>.+)", text, re.IGNORECASE)
    status = (assertion or english)['status'] if assertion or english else None
    # A current renter's nominal role may carry age/demographic modifiers, or
    # share the already-proved subject across adjacent comma predicates. These
    # words describe the status syntax only; they establish no demographic fact.
    professional_nominal = (r'(?:(?:[0-9]{1,3}岁(?:的)?)\s*)?'
        r'(?:[\u3400-\u9fff]{1,12}(?:人|籍|裔|国)\s*)?'
        r'(?:(?:男|女)(?:生|性)?\s*)?(?:上班族|职场人士)')
    def current_professional_nominal(value):
        return (not re.search(r'不|非|没|未|想|希望|准备|打算|是|为|说|将要|未来|以后', value)
            and bool(re.fullmatch(professional_nominal, value)))
    family_count = r"(?:[1-9][0-9]?|one|two|three|four|five|six|seven|eight|nine|ten)"
    family_subject = r"(?:一家[一二两三四五六七八九十0-9]+口|(?:a )?family of " + family_count + r")"
    if status is not None:
        # A second predicate/coordinate actor is not a descriptor of the first.
        if re.search(r"(?:是|并非|不是|但|而|说|想找|想租)|\b(?:but|and|he|she|they|is|are|says?)\b", status, re.IGNORECASE):
            return False
        if profile == RentalProfile.STUDENT and re.fullmatch(r"[^，,。；;!?！？]{0,64}(?:留学生|学生)|(?:an? )?students?(?: at [A-Za-z0-9 .&()-]{1,64})?", status, re.IGNORECASE):
            return True
        if profile == RentalProfile.PROFESSIONAL:
            return (current_professional_nominal(status) or bool(re.fullmatch(
                r"(?:一(?:名|位|个))?(?:上班族|职场人士)|(?:an? )?(?:working )?professional", status, re.IGNORECASE)))
        if profile == RentalProfile.FAMILY:
            return bool(re.fullmatch(r"(?:一(?:个|户))?家庭|一家|(?:an? )?family|" + family_subject, status, re.IGNORECASE))
    if profile == RentalProfile.STUDENT:
        subject = '(?:' + actor + ')?' if implicit_subject else actor
        schooling = re.fullmatch(subject + current
            + r"(?:在(?P<place>[^，,。；;!?！？]{1,80})(?:上学|就读)|就读于[^，,。；;!?！？]{1,80})", text)
        if schooling:
            place = schooling['place']
            # The opaque place span cannot absorb an operator governing the
            # following schooling predicate. These are polarity/tense classes,
            # not institution aliases or alternate need extraction.
            return place is None or not re.search(
                r'(?:不|没|未|没有|不再|未曾|不会|不想|尚未|还没|还未)[^，,。；;]{0,8}$|'
                r'准备|打算|计划|将要|即将|以后|未来|明年|明天|下(?:周|月|年)', place.strip())
        return False
    if profile == RentalProfile.PROFESSIONAL:
        subject = '(?:' + actor + ')?' if implicit_subject else actor
        return bool(implicit_subject and current_professional_nominal(text)
                    or re.fullmatch(subject + current + r"(?:在[^，,。；;!?！？]{1,64}(?:上班|工作)|做[^，,。；;!?！？]{1,64}工作|(?:办公室|公司|工厂|学校|医院|餐厅|酒店)(?:里)?(?:上班|工作))", text)
                    or re.fullmatch(r"(?:I|we) (?:work|am working|are working) (?:at|in) [A-Za-z0-9 .&()-]{1,64}", text, re.IGNORECASE))
    if profile == RentalProfile.FAMILY:
        # A closed household declaration carries its own renter subject; a
        # mention of someone else's children/family does not.
        housing = r"(?:(?:想|要|准备)?(?:整租|租|找|住|入住)[^，,。；;!?！？]*|\s+(?:looking for|want(?:s)?|need(?:s)?|seeking|renting|moving)[^，,。；;!?！？]*)"
        return bool(re.fullmatch(r"(?:我们)?" + family_subject + r"(?:" + housing + r")?", text, re.IGNORECASE))
    return False


def grounded_rental_profile(profile, message, *, quote=None, span=None, actor_context=None):
    """Current actual renter assertion, preserving whole-report ownership."""
    from api.domain.rental_user_choices import (
        owned_assertion_clauses,
        owned_assertion_scope,
    )
    def current_assertion(clause, start, end):
        # A backward-looking temporal qualification retracts the preceding
        # status; a separate account of an earlier school/job does not.
        qualifier = re.search(r'[^，,。；;!?！？\n]+', message[end:])
        if qualifier is not None and re.fullmatch(r'\s*(?:但|不过|但是)?\s*(?:那|这|上述情况|刚才说的)'
                    r'(?:是|都只是|只是)(?:以前|过去|之前|曾经)(?:的事|的情况|的身份|的经历)?\s*',
                qualifier.group()):
            return False
        # A modal-only lead-in scopes a later comma clause; do not drop it by
        # selecting just the status assertion as the model's evidence.
        left = max((message.rfind(p, 0, start) for p in "。；;！!\n"), default=-1) + 1
        lead = message[left:start]
        if re.search(r"(?:可能|也许|或许|大概|似乎|好像|貌似|不确定|\b(?:maybe|perhaps|possibly|not sure)\b)\s*[，,]\s*$", lead, re.IGNORECASE):
            return False
        proof = None
        if actor_context is not None:
            from api.domain.renter_actor import renter_assertion
            proof = renter_assertion(message, start, end, actor_context=actor_context)
            if proof is None:
                return False
        if _rental_profile_assertion(profile, clause) and owned_assertion_scope(message, start, end):
            return True
        if profile in {RentalProfile.PROFESSIONAL, RentalProfile.STUDENT}:
            from api.domain.renter_actor import renter_assertion
            proof = proof or renter_assertion(message, start, end, actor_context=actor_context)
            if proof is not None:
                return _rental_profile_assertion(profile, message[slice(*proof.predicate_span)],
                    implicit_subject=True)
        return False
    if span is not None:
        return message[slice(*span)] == quote and current_assertion(quote, *span)
    return any(current_assertion(clause, start, end) and (quote is None or clause in quote)
               for clause, start, end in owned_assertion_clauses(message, actor_context=actor_context))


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


def linked_total_budgets(state: PreferenceState) -> bool:
    values = {v.field: v for v in state.values}
    ordinary = values.get(PreferenceField.BUDGET_MAX_MONTHLY_SGD)
    pair = values.get(PreferenceField.TWO_OCCUPANT_BUDGET)
    return bool(ordinary and pair and ordinary.value == pair.value
                and ordinary.source_message_id == pair.source_message_id
                and not re.search(r"每人|单人|一个人|per person|each person|single.person", ordinary.evidence_text + pair.evidence_text, re.IGNORECASE))


def apply_preference_patch(
    prior: PreferenceState,
    patch: PreferencePatch,
    *,
    client_message_id: str,
    user_message: str,
    proposed_profile: RentalProfile | None,
    accepted_at: datetime | None = None,
    strict_proposal: bool = False,
    evidence_messages: dict[str, str] | None = None,
    reference_dates: dict | None = None,
    actor_context=None,
    owned_context=None,
    reset_reduction=None,
) -> PreferenceTransition:
    if actor_context is not None:
        from api.domain.renter_actor import validate_renter_actor_context
        validate_renter_actor_context(actor_context, owned_context=owned_context, message=user_message)
    if strict_proposal:
        # Model-led consultation has a distinct authority contract. Its typed
        # reducer does not re-run legacy lexical intent/number extraction.
        from api.domain.model_preferences import apply_model_preference_patch

        return apply_model_preference_patch(prior, patch,
            client_message_id=client_message_id, user_message=user_message,
            proposed_profile=proposed_profile, accepted_at=accepted_at,
            evidence_messages=evidence_messages, reference_dates=reference_dates,
            actor_context=actor_context, owned_context=owned_context,
            reset_reduction=reset_reduction)
    if evidence_messages:
        raise ValueError("recovered evidence requires model reducer")
    if patch.base_revision != prior.revision:
        raise PreferencePatchError(
            "stale preference revision",
            path="patch.base_revision",
            reason="stale_revision",
        )
    values = {item.field: item for item in prior.values}
    pending = {item.field: item for item in prior.pending_clarifications}
    changed = False
    acknowledgements = {a.field: a for a in prior.consultation.acknowledgements}
    operations = list(patch.operations)
    budget_fields = {PreferenceField.BUDGET_MAX_MONTHLY_SGD, PreferenceField.TWO_OCCUPANT_BUDGET}
    updates = [op for op in operations if op.field in budget_fields]
    if len(updates) == 1 and linked_total_budgets(prior):
        update = updates[0]
        if not re.search(r"每人|单人|一个人|per person|each person|single.person", update.evidence_text, re.IGNORECASE):
            other = next(field for field in budget_fields if field != update.field)
            operations.append(update.model_copy(update={"field": other}))
    for index, operation in enumerate(operations):
        previous_value = values.get(operation.field)
        priority_only = bool(
            operation.op == "set"
            and operation.importance is not None
            and previous_value is not None
            and operation.value == previous_value.value
            and not re.search(
                r"最好|希望|倾向|尽量|有更好|可有可无|nice.to.have|optional|必须|最多|不能超过|preferably|ideally|must|only|at most",
                operation.evidence_text,
                re.IGNORECASE,
            )
        )
        if priority_only and operation.field in ROOM_BOOLEAN_FIELDS:
            literal = room_requirement_literal(operation.field, operation.evidence_text)
            if literal is not None and literal is not previous_value.value:
                priority_only = False
        if priority_only:
            operation = operation.model_copy(
                update={"strength": previous_value.strength}
            )
        if (
            operation.op == "set"
            and previous_value is not None
            and operation.field
            in {
                PreferenceField.BUDGET_MAX_MONTHLY_SGD,
                PreferenceField.TWO_OCCUPANT_BUDGET,
            }
        ):
            clause = requirement_clause(user_message, operation.evidence_text)
            explicit, conflict = explicit_strength(clause, approximate=True)
            if conflict:
                raise PreferencePatchError(
                    "budget strength is conflicting",
                    path=f"patch.operations.{index}.strength",
                    reason="explicit_strength_mismatch",
                    field=operation.field,
                )
            cap = bool(
                re.search(
                    r"最多|上限|不超过|不能超过|至多|maximum|at most|no more than",
                    clause,
                    re.IGNORECASE,
                )
            )
            operation = operation.model_copy(
                update={
                    "strength": PreferenceStrength.HARD
                    if cap
                    else explicit or previous_value.strength
                }
            )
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
        if (
            operation.op == "set"
            and not priority_only
            and operation.field == PreferenceField.RENTAL_PRIVACY
            and operation.value == "private_room"
            and re.fullmatch(
                r"(?:想|要|希望)?(?:租|找)?(?:一个|一间|个|间|a|one|single)?\s*(?:房间|房|room)",
                operation.evidence_text.strip(),
                re.IGNORECASE,
            )
        ):
            raise PreferencePatchError(
                "private bedroom is not established",
                path=f"patch.operations.{index}.value",
                reason="ambiguous_privacy",
                field=operation.field,
            )
        if (
            operation.op == "set"
            and not priority_only
            and operation.field == PreferenceField.HOUSEHOLD_OCCUPANTS
            and household_counts(operation.evidence_text) != {operation.value}
        ):
            raise PreferencePatchError(
                "household count lacks explicit people evidence",
                path=f"patch.operations.{index}.value",
                reason="literal_value_mismatch" if household_counts(operation.evidence_text) else "ungrounded_household_count", field=operation.field,
            )
        if (
            operation.op == "set"
            and not priority_only
            and operation.field in ROOM_BOOLEAN_FIELDS
        ):
            clause = requirement_clause(user_message, operation.evidence_text)
            literal = room_requirement_literal(operation.field, clause)
            if literal is None or literal is not operation.value:
                raise PreferencePatchError(
                    "room requirement is ambiguous or disagrees with evidence",
                    path=f"patch.operations.{index}.value",
                    reason="room_requirement_evidence_mismatch",
                    field=operation.field,
                )
        if operation.op == "set" and not priority_only:
            clause = requirement_clause(user_message, operation.evidence_text)
            from api.domain.requirement_semantics import is_place_location_query
            if operation.field in {PreferenceField.DESTINATION_SCHOOL, PreferenceField.DESTINATION_WORKPLACE,
                                   PreferenceField.DESTINATION_FREQUENT, PreferenceField.LOCATION_AREA} and is_place_location_query(clause):
                raise PreferencePatchError("place information question is not a rental criterion",
                    path=f"patch.operations.{index}", reason="place_question_not_preference", field=operation.field)
            from api.domain.requirement_semantics import private_bedroom_not_unit_size
            if operation.field == PreferenceField.BEDROOMS_MINIMUM and private_bedroom_not_unit_size(clause):
                raise PreferencePatchError("private bedroom is not whole-unit size", path=f"patch.operations.{index}", reason="private_bedroom_not_unit_size", field=operation.field)
            if operation.field == PreferenceField.TRANSIT_MRT and station_reference_not_requirement(clause):
                raise PreferencePatchError("station is only a comparator or journey mode", path=f"patch.operations.{index}.value", reason="station_reference_not_requirement", field=operation.field)
            if operation.field == PreferenceField.POLICY_PETS and tenant_has_no_pets(clause):
                raise PreferencePatchError("tenant fact is not a property restriction", path=f"patch.operations.{index}.value", reason="tenant_fact_not_property_requirement", field=operation.field)
            if operation.field == PreferenceField.MOVE_IN_DATE_RANGE:
                expected = relative_calendar_month(clause)
                if expected and operation.value != expected:
                    raise PreferencePatchError("relative calendar month disagrees with Singapore clock", path=f"patch.operations.{index}.value", reason="relative_calendar_mismatch", field=operation.field)
            if operation.field == PreferenceField.LOCATION_AREA and non_residential_reference(user_message, str(operation.value)):
                raise PreferencePatchError("destination or partial name is not a residence", path=f"patch.operations.{index}.value", reason="destination_reference_not_residence", field=operation.field)
            if operation.field == PreferenceField.MOVE_IN_DATE_RANGE and approximate_date(requirement_clause(user_message, operation.evidence_text)):
                raise PreferencePatchError("approximate date has no confirmed day boundaries", path=f"patch.operations.{index}.value", reason="unconfirmed_date_boundaries", field=operation.field)
            if operation.field in {PreferenceField.BUDGET_MAX_MONTHLY_SGD, PreferenceField.TWO_OCCUPANT_BUDGET}:
                amounts = {float(n.replace(",", "")) for n in re.findall(r"(?<![0-9])([0-9]{1,3}(?:,[0-9]{3})+|[0-9]{3,6})(?![0-9])", clause)}
                if amounts and operation.value not in amounts:
                    raise PreferencePatchError("rent amount disagrees with quote", path=f"patch.operations.{index}", reason="literal_value_mismatch", field=operation.field)
            if operation.field == PreferenceField.BUDGET_TARGET_MONTHLY_SGD:
                target = budget_target_literal(clause)
                quoted_amounts = {float(n.replace(",", "")) for n in re.findall(r"(?<![0-9])([0-9]{1,3}(?:,[0-9]{3})+|[0-9]{3,6})(?![0-9])", operation.evidence_text)}
                goal = re.search(r"最好|理想|目标|ideal|prefer|target|goal", clause, re.IGNORECASE)
                if operation.strength != PreferenceStrength.SOFT or not goal or operation.value not in quoted_amounts or (target and target[0] != operation.value):
                    raise PreferencePatchError("target rent requires explicit soft target evidence", path=f"patch.operations.{index}", reason="ungrounded_budget_target", field=operation.field)
            if operation.field == PreferenceField.HOUSEHOLD_PETS and household_pet_literal(operation.evidence_text) != operation.value:
                raise PreferencePatchError("household pets require possession evidence", path=f"patch.operations.{index}", reason="ungrounded_pet_fact", field=operation.field)
            if operation.field == PreferenceField.HOUSEHOLD_OCCUPANTS and operation.strength == PreferenceStrength.SOFT:
                raise PreferencePatchError("stated household size is capacity, not a soft preference", path=f"patch.operations.{index}.strength", reason="explicit_strength_mismatch", field=operation.field, expected_strength=PreferenceStrength.HARD, actual_strength=operation.strength)
            if operation.field == PreferenceField.BEDROOMS_MINIMUM and previous_value is not None and previous_value.strength == PreferenceStrength.HARD and operation.value <= previous_value.value and operation.strength == PreferenceStrength.SOFT and explicit_strength(clause)[0] != PreferenceStrength.SOFT:
                raise PreferencePatchError("lowering a floor does not waive the new floor", path=f"patch.operations.{index}.strength", reason="explicit_strength_mismatch", field=operation.field, expected_strength=PreferenceStrength.HARD, actual_strength=operation.strength)
            if operation.field == PreferenceField.BEDROOMS_MINIMUM:
                literal_count = bedroom_minimum_literal(clause)
                if literal_count is None or literal_count != operation.value:
                    raise PreferencePatchError("bedroom count is not established", path=f"patch.operations.{index}", reason="ambiguous_literal_value", field=operation.field)
            if operation.field == PreferenceField.COMMUTE_FREQUENCY:
                literal_frequency = frequency_literal(requirement_clause(user_message, operation.evidence_text))
                if literal_frequency is None or not normalized_frequency(str(operation.value)) or normalized_frequency(str(operation.value)) != normalized_frequency(literal_frequency):
                    raise PreferencePatchError("frequency requires its stated period", path=f"patch.operations.{index}.value", reason="ungrounded_frequency_period", field=operation.field)
        inactive_room_permission = operation.field in ROOM_BOOLEAN_FIELDS and (
            (
                operation.field == PreferenceField.LANDLORD_RESIDENT_ACCEPTED
                and operation.value is True
            )
            or (
                operation.field != PreferenceField.LANDLORD_RESIDENT_ACCEPTED
                and operation.value is False
            )
        )
        if operation.op == "set" and operation.field == PreferenceField.COMMUTE_MAX_MINUTES and not priority_only and not DURATION.search(operation.evidence_text):
            raise PreferencePatchError("commute minutes lack duration evidence", path=f"patch.operations.{index}.value", reason="ungrounded_duration", field=operation.field)
        if operation.op == "set" and operation.field == PreferenceField.COMMUTE_MODE and operation.value == "walk" and re.search(r"(?:步行|走).{0,8}(?:到|去).{0,8}(?:地铁|MRT)|walk.{0,12}(?:to|from).{0,12}(?:MRT|station)", requirement_clause(user_message, operation.evidence_text), re.IGNORECASE):
            raise PreferencePatchError("station access is not whole-trip mode", path=f"patch.operations.{index}.value", reason="access_leg_not_commute_mode", field=operation.field)
        if operation.op == "set" and operation.field == PreferenceField.COMMUTE_MODE and not priority_only:
            mode_literals = {
                "public_transport": r"公共交通|公交|巴士|地铁|MRT|public.transport|bus|train",
                "walk": r"步行|走路|walk",
                "drive": r"开车|驾车|自驾|driv",
                "cycle": r"骑车|骑行|自行车|cycl|bik",
            }
            if not re.search(mode_literals[str(operation.value)], operation.evidence_text, re.IGNORECASE):
                raise PreferencePatchError("commute mode requires stated transport evidence", path=f"patch.operations.{index}.value", reason="ungrounded_commute_mode", field=operation.field)
        if operation.op == "set" and operation.field == PreferenceField.DESTINATION_FREQUENT and not priority_only and not frequent_travel_intent(requirement_clause(user_message, operation.evidence_text)):
            raise PreferencePatchError("frequent destination lacks travel intent", path=f"patch.operations.{index}.value", reason="ungrounded_frequent_destination", field=operation.field)
        if operation.op == "set" and operation.field == PreferenceField.DESTINATION_FREQUENT and _normalized(str(operation.value)) not in _normalized(operation.evidence_text):
            raise PreferencePatchError("frequent destination/frequency must quote the renter", path=f"patch.operations.{index}.value", reason="ungrounded_frequent_destination", field=operation.field)
        if (
            operation.op == "set"
            and not inactive_room_permission
            and not priority_only
            and operation.field
            in {
                PreferenceField.LOCATION_AREA,
                PreferenceField.DESTINATION_SCHOOL,
                PreferenceField.DESTINATION_WORKPLACE,
                PreferenceField.DESTINATION_FREQUENT,
                PreferenceField.FURNISHING,
                PreferenceField.TRANSIT_MRT,
                PreferenceField.COMMUTE_MAX_MINUTES,
                PreferenceField.LEASE_TERM,
                *ROOM_BOOLEAN_FIELDS,
            }
        ):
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
                    duration_clause = normalize_public_alternatives(clause) if is_commute else clause
                    ambiguous = AMBIGUOUS_DURATION.search(duration_clause) or RANGE_OR_MINIMUM.search(duration_clause)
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
        if not priority_only:
            acknowledgements.pop(operation.field, None)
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
            mode_change = (
                operation.field == PreferenceField.BEDROOMS_MINIMUM
                and any(
                    op.field == PreferenceField.RENTAL_MODE
                    and op.op == "set"
                    and op.value == "shared"
                    for op in patch.operations
                )
                and re.search(
                    r"改成|改为|换成|instead|switch",
                    operation.evidence_text,
                    re.IGNORECASE,
                )
            )
            scoped_replacement = (
                operation.field == PreferenceField.LOCATION_AREA and flexible_residence(operation.evidence_text)
            ) or (
                operation.field == PreferenceField.MOVE_IN_DATE_RANGE
                and approximate_date(operation.evidence_text)
                and re.search(r"改到|改成|改为|换成|instead|change", operation.evidence_text, re.IGNORECASE)
            ) or (
                operation.field == PreferenceField.COMMUTE_MAX_MINUTES
                and re.search(r"没有.{0,6}通勤.{0,6}(?:要求|限制)", operation.evidence_text)
            )
            if not _REMOVAL_MARKERS.search(operation.evidence_text) and not mode_change and not scoped_replacement:
                raise PreferencePatchError(
                    "remove requires explicit cancellation evidence",
                    path=f"patch.operations.{index}.evidence_text",
                    reason="missing_cancellation",
                )
            if operation.field in values:
                values.pop(operation.field)
                changed = True
            continue
        # Explicitly making cooking optional cancels the older qualitative alias.
        # Requiring permission alone must NOT erase a retained heavy/light detail.
        if (
            operation.field == PreferenceField.COOKING_REQUIRED
            and operation.value is False
        ):
            if values.pop(PreferenceField.POLICY_COOKING, None) is not None:
                changed = True
            pending.pop(PreferenceField.POLICY_COOKING, None)
        previous = values.get(operation.field)
        importance = operation.importance or (
            previous.importance if previous else PreferenceImportance.IMPORTANT
        )
        if operation.importance is not None:
            importance_markers = {
                PreferenceImportance.PRIMARY: r"最重要|首要|第一优先|top priority|most important",
                PreferenceImportance.IMPORTANT: r"重要|其次|优先|important|priority",
                PreferenceImportance.NICE_TO_HAVE: r"有更好|可有可无|不重要|顺便|nice.to.have|optional|not important",
            }
            subjects = {
                PreferenceField.BUDGET_MAX_MONTHLY_SGD: r"预算|租金|价格|budget|price|rent",
                PreferenceField.TWO_OCCUPANT_BUDGET: r"双人|两人|two.person|two occupants",
                PreferenceField.LOCATION_AREA: r"地点|位置|区域|location|area",
                PreferenceField.COMMUTE_MAX_MINUTES: r"通勤|commute",
                PreferenceField.FURNISHING: r"家具|furnish",
                PreferenceField.RENTAL_PRIVACY: r"隐私|卧室|房间|privacy|bedroom|room",
                PreferenceField.LANDLORD_RESIDENT_ACCEPTED: r"屋主|房东|landlord|owner",
                PreferenceField.PRIVATE_BATHROOM_REQUIRED: r"独卫|独立卫生间|private bathroom|ensuite",
                PreferenceField.COOKING_REQUIRED: r"做饭|煮饭|cook",
                PreferenceField.UTILITIES_INCLUDED_REQUIRED: r"水电|utilities",
                PreferenceField.LEASE_TERM: r"租期|lease",
                PreferenceField.HOUSEHOLD_OCCUPANTS: r"人数|入住|occupant",
            }
            grounded_importance = any(
                re.search(importance_markers[importance], clause, re.IGNORECASE)
                and re.search(
                    subjects.get(operation.field, re.escape(operation.field.value)),
                    clause,
                    re.IGNORECASE,
                )
                and (
                    importance == PreferenceImportance.NICE_TO_HAVE
                    or not re.search(r"不重要|not important", clause, re.IGNORECASE)
                )
                for clause in re.split(r"[，,。；;!?！？\n]", operation.evidence_text)
            )
            if not grounded_importance:
                raise PreferencePatchError(
                    "importance lacks explicit evidence",
                    path=f"patch.operations.{index}.importance",
                    reason="ungrounded_importance",
                    field=operation.field,
                )
        item = PreferenceValue(
            field=operation.field,
            value=operation.value,
            strength=operation.strength,
            source_message_id=operation.source_message_id,
            evidence_text=operation.evidence_text,
            importance=importance,
            importance_source_message_id=(
                operation.source_message_id
                if operation.importance
                else previous.importance_source_message_id
                if previous
                else None
            ),
            importance_evidence_text=(
                operation.evidence_text
                if operation.importance
                else previous.importance_evidence_text
                if previous
                else None
            ),
            updated_at=accepted_at,
            task_revision=prior.revision + 1,
            evidence_span=evidence_span(operation.evidence_text, user_message),
        )
        if (
            previous is not None
            and operation.importance is not None
            and previous.value == item.value
            and previous.strength == item.strength
        ):
            # Priority-only updates do not turn a new priority phrase into the
            # provenance of an older confirmed numeric/location value.
            item = item.model_copy(
                update={
                    "source_message_id": previous.source_message_id,
                    "evidence_text": previous.evidence_text,
                    "evidence_span": previous.evidence_span,
                    "task_revision": previous.task_revision,
                    "source": previous.source,
                    "memory_origin": previous.memory_origin,
                }
            )
        if values.get(operation.field) != item:
            values[operation.field] = item
            changed = True
    # An explicit canonical cooking update supersedes the equivalent legacy
    # alias, including cancellation; nuanced policies are retained separately.
    if any(op.field == PreferenceField.COOKING_REQUIRED for op in patch.operations):
        legacy = values.get(PreferenceField.POLICY_COOKING)
        if legacy and str(legacy.value).strip().casefold() in COOKING_ALLOWED_ALIASES:
            values.pop(PreferenceField.POLICY_COOKING)
            pending.pop(PreferenceField.POLICY_COOKING, None)
            changed = True
    budget = values.get(PreferenceField.BUDGET_MAX_MONTHLY_SGD)
    pair_budget = values.get(PreferenceField.TWO_OCCUPANT_BUDGET)
    if (budget and pair_budget and budget.value == pair_budget.value
            and budget.source_message_id == pair_budget.source_message_id == client_message_id
            and budget.strength != pair_budget.strength
            and not re.search(r"每人|单人|一个人|per person|each person|single.person", budget.evidence_text + pair_budget.evidence_text, re.IGNORECASE)):
        raise PreferencePatchError("one total budget cannot have conflicting strengths", path="patch.operations", reason="inconsistent_total_budget", field=PreferenceField.TWO_OCCUPANT_BUDGET)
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
        # Missing optional routing inputs are not user-stated ambiguities.
        # Each technical clarification needs evidence about that exact topic.
        clarification_topics = {
            PreferenceField.DESTINATION_FREQUENT: r"经常去|常去|一般去|通常去|每天去|每周.{0,8}去|frequently visit|often go to|usual destination",
            PreferenceField.COMMUTE_FREQUENCY: r"每周|一周|每天|每日|周几|几次|几天|frequency|daily|weekly|per week|a week",
            PreferenceField.TRANSIT_MRT: r"\bMRT\b|地铁|站点|车站|\bstation\b|\b(?:green|red|yellow|blue|purple|brown|east.west|north.south)\s+line\b|绿线|红线|黄线|蓝线|紫线|棕线",
            PreferenceField.COMMUTE_MODE: r"交通方式|出行方式|公共交通|公交|巴士|地铁|MRT|步行|开车|驾车|骑车|骑行|transport|walk|driv|cycl|bik|train|bus",
            PreferenceField.COMMUTE_TIME_SEMANTICS: r"出发|到达|抵达|depart|arriv",
            PreferenceField.COMMUTE_TIME_WINDOW: r"时段|几点|早上|上午|下午|晚上|\d{1,2}[:：]\d{2}|a\.?m\.?|p\.?m\.?|departure time|arrival time",
            PreferenceField.LEASE_TERM: r"租期|租多久|租.{0,8}(?:年|月)|住.{0,8}(?:年|月)|lease|tenancy|year",
        }
        if clarification.field == PreferenceField.TRANSIT_MRT and station_reference_not_requirement(requirement_clause(user_message, clarification.evidence_text)):
            raise PreferencePatchError("station reference is not a proximity ambiguity", path="patch.clarifications", reason="invalid_clarification_topic", field=clarification.field)
        if (clarification.field == PreferenceField.LOCATION_AREA
                and any(field in values for field in (PreferenceField.DESTINATION_WORKPLACE, PreferenceField.DESTINATION_SCHOOL, PreferenceField.DESTINATION_FREQUENT))
                and re.search(r"(?:do not|don't) (?:need|have) to live (?:there|near)|不需要住在|不必住在", clarification.evidence_text, re.IGNORECASE)
                and not re.search(r"不确定|没决定|not sure|undecided|whether", clarification.evidence_text, re.IGNORECASE)):
            raise PreferencePatchError("denied residential necessity is not an unresolved destination", path="patch.clarifications", reason="unnecessary_residential_clarification", field=clarification.field)
        topic = clarification_topics.get(clarification.field)
        if clarification.field == PreferenceField.DESTINATION_FREQUENT and not frequent_travel_intent(clarification.evidence_text):
            raise PreferencePatchError(
                "frequent-destination ambiguity requires affirmed travel intent",
                path=f"patch.clarifications.{index}.evidence_text",
                reason="ungrounded_clarification_topic",
                field=clarification.field,
            )
        if (clarification.field == PreferenceField.MOVE_IN_DATE_RANGE
                and approximate_date(clarification.evidence_text)
                and not re.search(r"或|还是|冲突|不确定|\bor\b|unsure", clarification.evidence_text, re.IGNORECASE)):
            raise PreferencePatchError(
                "a coarse move-in period is retained, not a parser ambiguity",
                path=f"patch.clarifications.{index}.evidence_text",
                reason="unconfirmed_date_boundaries",
                field=clarification.field,
            )
        if topic and not re.search(topic, clarification.evidence_text, re.IGNORECASE):
            raise PreferencePatchError(
                "clarification does not concern a stated requirement topic",
                path=f"patch.clarifications.{index}.evidence_text",
                reason="ungrounded_clarification_topic",
                field=clarification.field,
            )
        if pending.get(clarification.field) != clarification:
            pending[clarification.field] = clarification
            changed = True
    seen_acknowledgements = set()
    ack_subjects = {
        PreferenceField.LOCATION_AREA: (
            r"区域|地区|(?<!工作)(?<!公司)(?<!通勤)地点|哪里|\barea\b|(?<!work )\blocation\b|\banywhere\b"
        ),
        PreferenceField.MOVE_IN_DATE_RANGE: r"日期|入住|时间|date|mov(?:e|ing).?in|when",
        PreferenceField.BUDGET_MAX_MONTHLY_SGD: r"预算|租金|价格|budget|price|rent",
        PreferenceField.LEASE_TERM: r"租期|多久|lease|duration",
        PreferenceField.DESTINATION_WORKPLACE: r"工作|公司|单位|work|office",
        PreferenceField.RENTAL_MODE: r"整租|合租|房间|租住|unit|room",
        PreferenceField.RENTAL_PRIVACY: r"卧室|房间|床位|搭房|room|privacy|bed",
        PreferenceField.LANDLORD_RESIDENT_ACCEPTED: r"房东|屋主|landlord|owner",
        PreferenceField.PRIVATE_BATHROOM_REQUIRED: r"独卫|独立卫生间|浴室|bathroom|ensuite",
        PreferenceField.COOKING_REQUIRED: r"做饭|煮饭|cook",
        PreferenceField.POLICY_VISITORS: r"访客|来访|visitors?|guests?",
        PreferenceField.UTILITIES_INCLUDED_REQUIRED: r"水电|utilities",
        PreferenceField.TWO_OCCUPANTS_REQUIRED: r"两人|双人|two people|two occupants",
        PreferenceField.TWO_OCCUPANT_BUDGET: r"双人|两人|two.person",
        PreferenceField.COMMUTE_MODE: r"交通|出行|通勤|transport|commute|mode",
        PreferenceField.COMMUTE_TIME_SEMANTICS: r"出发|到达|depart|arrive",
        PreferenceField.COMMUTE_TIME_WINDOW: r"时段|时间|出发|到达|time|depart|arrive",
    }
    for index, ack in enumerate(patch.acknowledgements):
        if ack.field in seen_acknowledgements:
            raise PreferencePatchError(
                "duplicate acknowledgement",
                path=f"patch.acknowledgements.{index}",
                reason="duplicate_acknowledgement",
                field=ack.field,
            )
        seen_acknowledgements.add(ack.field)

        marker = (
            r"不限|都可以|均可|灵活|无所谓|随便|flexible|any|no preference"
            if ack.status == "flexible"
            else r"暂不|不想|不愿|不方便|不提供|不透露|prefer not|rather not|not share|not say"
        )
        if (
            ack.source_message_id != client_message_id
            or not _evidence_is_grounded(ack.evidence_text, user_message)
            or not any(
                (re.search(marker, clause, re.IGNORECASE) or (
                    ack.field == PreferenceField.LOCATION_AREA and ack.status == "flexible" and flexible_residence(clause)
                ) or (
                    ack.field == PreferenceField.POLICY_VISITORS and ack.status == "flexible"
                    and any(f.topic == "visitors" and f.value == "flexible" for f in project_user_choices((clause,)))
                ))
                and (
                    re.search(
                        ack_subjects.get(ack.field, r"(?!)"), clause, re.IGNORECASE
                    )
                    or (
                        ack.field in prior.consultation.last_question_fields
                        and not any(
                            re.search(subject, clause, re.IGNORECASE)
                            for subject in ack_subjects.values()
                        )
                    )
                )
                for clause in re.split(r"[，,。；;!?！？\n]", ack.evidence_text)
            )
        ):
            raise PreferencePatchError(
                "acknowledgement lacks evidence",
                path=f"patch.acknowledgements.{index}",
                reason="ungrounded_acknowledgement",
                field=ack.field,
            )
        if (
            ack.status == "flexible"
            and ack.field in values
            and values[ack.field].value != "any"
        ):
            # A flexibility annotation cannot silently remove a saved hard constraint.
            raise PreferencePatchError(
                "explicit removal required",
                path=f"patch.acknowledgements.{index}",
                reason="conflicting_acknowledgement",
                field=ack.field,
            )
        acknowledgements[ack.field] = ack
        pending.pop(ack.field, None)
        changed = True
    explicit_order = {
        op.importance for op in patch.operations if op.importance is not None
    }
    if len(explicit_order) > 1 and PreferenceField.PRIORITY in pending:
        pending.pop(PreferenceField.PRIORITY)
        changed = True
    old_mode = next(
        (v.value for v in prior.values if v.field == PreferenceField.RENTAL_MODE), None
    )
    mode = values.get(PreferenceField.RENTAL_MODE)
    if (
        old_mode == "whole_unit"
        and mode
        and mode.value == "shared"
        and PreferenceField.BEDROOMS_MINIMUM in values
    ):
        pending[PreferenceField.BEDROOMS_MINIMUM] = PreferenceClarification(
            field=PreferenceField.BEDROOMS_MINIMUM,
            reason="已改成租房间，之前整租的卧室数要求是否取消？",
            source_message_id=client_message_id,
            evidence_text=mode.evidence_text,
        )
    profile = prior.profile
    if proposed_profile is not None and proposed_profile != profile:
        if not grounded_rental_profile(proposed_profile, user_message):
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
            consultation=prior.consultation.model_copy(
                update={"acknowledgements": tuple(acknowledgements.values())}
            ),
        ),
        changed=changed,
    )


def empty_preference_state() -> PreferenceState:
    return PreferenceState()


def whole_unit_capacity_covers_two(state: PreferenceState) -> bool:
    values = {v.field:v for v in state.values}
    mode = values.get(PreferenceField.RENTAL_MODE)
    people = values.get(PreferenceField.HOUSEHOLD_OCCUPANTS)
    return bool(mode and mode.value == "whole_unit" and people and people.strength == PreferenceStrength.HARD and people.value >= 2)


COOKING_ALLOWED_ALIASES = {"allowed", "yes", "cooking allowed", "允许", "允许做饭", "可以做饭", "可做饭"}


def redundant_cooking_policy(state: PreferenceState) -> bool:
    values = {v.field:v for v in state.values}
    legacy, canonical = values.get(PreferenceField.POLICY_COOKING), values.get(PreferenceField.COOKING_REQUIRED)
    return bool(legacy and str(legacy.value).strip().casefold() in COOKING_ALLOWED_ALIASES and canonical and (
        canonical.value is True and (canonical.strength == PreferenceStrength.HARD or legacy.strength == PreferenceStrength.SOFT)
        or canonical.value is False and room_requirement_literal(PreferenceField.COOKING_REQUIRED, canonical.evidence_text) is False))

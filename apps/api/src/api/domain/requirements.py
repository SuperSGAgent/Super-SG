from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

RULE_SET_VERSION = "spec-006-v1"
MAX_EXPLANATION_LENGTH = 280
MAX_IDENTIFIER_LENGTH = 128


class RequirementModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FrozenRequirementModel(RequirementModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CriterionType(StrEnum):
    MONTHLY_RENT_SGD = "monthly_rent_sgd"
    BEDROOMS = "bedrooms"
    BATHROOMS = "bathrooms"
    FLOOR_AREA_SQFT = "floor_area_sqft"
    MOVE_IN_TIMING = "move_in_timing"
    TARGET_LOCATION = "target_location"
    COMMUTE_ANCHOR = "commute_anchor"
    TRANSIT_PREFERENCE = "transit_preference"
    FURNISHING_STATUS = "furnished_status"


SUPPORTED_CRITERIA = tuple(CriterionType)


class ValueStatus(StrEnum):
    UNKNOWN = "UNKNOWN"
    CONFIRMED = "CONFIRMED"
    AMBIGUOUS = "AMBIGUOUS"
    CONTRADICTORY = "CONTRADICTORY"


class RequirementKind(StrEnum):
    HARD = "HARD"
    SOFT = "SOFT"
    UNSPECIFIED = "UNSPECIFIED"


class ProductStatus(StrEnum):
    COLLECTING = "COLLECTING"
    READY = "READY"


class ProposalAction(StrEnum):
    SET = "SET"
    SUPERSEDE = "SUPERSEDE"
    RESOLVE = "RESOLVE"


def _clean_bounded(value: str, name: str, maximum: int) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} must not be blank")
    if len(cleaned) > maximum:
        raise ValueError(f"{name} is too long")
    return cleaned


class NumericRange(FrozenRequirementModel):
    minimum: Decimal | None = None
    maximum: Decimal | None = None
    minimum_inclusive: bool = True
    maximum_inclusive: bool = True

    @field_validator("minimum", "maximum", mode="before")
    @classmethod
    def finite_non_negative(cls, value: Any) -> Decimal | None:
        if value is None:
            return None
        if isinstance(value, bool):
            raise TypeError("numeric boundary must be non-negative")
        try:
            result = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError) as error:
            raise ValueError("numeric boundary must be non-negative") from error
        if not result.is_finite() or result < 0:
            raise ValueError("numeric boundary must be non-negative")
        return result

    @model_validator(mode="after")
    def valid_interval(self) -> NumericRange:
        if self.minimum is None and self.maximum is None:
            raise ValueError("numeric range requires a boundary")
        if self.minimum is not None and self.maximum is not None:
            if self.minimum > self.maximum:
                raise ValueError("numeric range minimum exceeds maximum")
            if self.minimum == self.maximum and not (
                self.minimum_inclusive and self.maximum_inclusive
            ):
                raise ValueError("numeric range is empty")
        return self


class DateWindow(FrozenRequirementModel):
    earliest: date | None = None
    latest: date | None = None
    earliest_inclusive: bool = True
    latest_inclusive: bool = True

    @model_validator(mode="after")
    def valid_interval(self) -> DateWindow:
        if self.earliest is None and self.latest is None:
            raise ValueError("date window requires a boundary")
        if self.earliest and self.latest:
            if self.earliest > self.latest:
                raise ValueError("date window earliest exceeds latest")
            if self.earliest == self.latest and not (
                self.earliest_inclusive and self.latest_inclusive
            ):
                raise ValueError("date window is empty")
        return self


def validate_criterion_value(criterion: CriterionType, value: Any) -> Any:
    if criterion == CriterionType.MONTHLY_RENT_SGD:
        return NumericRange.model_validate(value)
    if criterion in {CriterionType.BEDROOMS, CriterionType.BATHROOMS}:
        parsed = NumericRange.model_validate(value)
        for boundary in (parsed.minimum, parsed.maximum):
            if boundary is not None and boundary != boundary.to_integral_value():
                raise ValueError(f"{criterion.value} boundaries must be integers")
        return parsed
    if criterion == CriterionType.FLOOR_AREA_SQFT:
        return NumericRange.model_validate(value)
    if criterion == CriterionType.MOVE_IN_TIMING:
        return DateWindow.model_validate(value)
    if criterion in {CriterionType.TARGET_LOCATION, CriterionType.COMMUTE_ANCHOR}:
        if not isinstance(value, str):
            raise ValueError(f"{criterion.value} must be text")
        return _clean_bounded(value, criterion.value, 240)
    if criterion == CriterionType.TRANSIT_PREFERENCE:
        if not isinstance(value, str):
            raise ValueError("transit_preference must be text")
        return _clean_bounded(value, criterion.value, 240)
    if criterion == CriterionType.FURNISHING_STATUS:
        if value not in {"furnished", "partially_furnished", "unfurnished"}:
            raise ValueError("furnished_status must be a canonical furnishing value")
        return value
    raise ValueError("unsupported criterion")


class CriterionHistory(FrozenRequirementModel):
    value: Any
    status: ValueStatus
    kind: RequirementKind
    source_turn_id: str = Field(max_length=MAX_IDENTIFIER_LENGTH)
    source_turn_revision: int = Field(ge=1)
    source_state_revision: int = Field(ge=0)
    explanation: str = Field(max_length=MAX_EXPLANATION_LENGTH)

    @field_validator("source_turn_id", "explanation")
    @classmethod
    def non_blank(cls, value: str) -> str:
        return _clean_bounded(value, "provenance text", MAX_EXPLANATION_LENGTH)


class CriterionEntry(FrozenRequirementModel):
    criterion: CriterionType
    value: Any = None
    status: ValueStatus = ValueStatus.UNKNOWN
    kind: RequirementKind = RequirementKind.UNSPECIFIED
    source_turn_id: str | None = None
    source_turn_revision: int | None = Field(default=None, ge=1)
    source_state_revision: int | None = Field(default=None, ge=0)
    explanation: str | None = Field(default=None, max_length=MAX_EXPLANATION_LENGTH)
    history: tuple[CriterionHistory, ...] = ()

    @model_validator(mode="after")
    def consistent_entry(self) -> CriterionEntry:
        provenance = (
            self.source_turn_id,
            self.source_turn_revision,
            self.source_state_revision,
            self.explanation,
        )
        if self.status == ValueStatus.UNKNOWN:
            if self.value is not None or any(item is not None for item in provenance):
                raise ValueError("unknown criterion cannot contain value or provenance")
            if self.kind != RequirementKind.UNSPECIFIED:
                raise ValueError("unknown criterion cannot have hard/soft classification")
        else:
            if self.value is None or any(item is None for item in provenance):
                raise ValueError("non-unknown criterion requires value and provenance")
            object.__setattr__(
                self, "value", validate_criterion_value(self.criterion, self.value)
            )
        return self


class UnsupportedClaim(FrozenRequirementModel):
    name: str = Field(max_length=80)
    source_turn_id: str = Field(max_length=MAX_IDENTIFIER_LENGTH)
    source_turn_revision: int = Field(ge=1)
    explanation: str = Field(max_length=MAX_EXPLANATION_LENGTH)

    @field_validator("name", "source_turn_id", "explanation")
    @classmethod
    def non_blank(cls, value: str) -> str:
        return _clean_bounded(value, "unsupported claim field", MAX_EXPLANATION_LENGTH)


class RequirementState(FrozenRequirementModel):
    conversation_id: str = Field(max_length=MAX_IDENTIFIER_LENGTH)
    state_revision: int = Field(ge=0)
    last_turn_revision: int = Field(ge=0)
    accepted_turn_ids: tuple[str, ...] = ()
    criteria: tuple[CriterionEntry, ...]
    unsupported_claims: tuple[UnsupportedClaim, ...] = ()
    status: ProductStatus = ProductStatus.COLLECTING
    unresolved_fields: tuple[CriterionType, ...] = ()
    readiness_explanation: str = Field(max_length=MAX_EXPLANATION_LENGTH)
    rule_set_version: Literal["spec-006-v1"] = RULE_SET_VERSION

    @field_validator("conversation_id")
    @classmethod
    def opaque_identity(cls, value: str) -> str:
        return _clean_bounded(value, "conversation_id", MAX_IDENTIFIER_LENGTH)

    @model_validator(mode="after")
    def exact_criterion_surface(self) -> RequirementState:
        keys = tuple(item.criterion for item in self.criteria)
        if keys != SUPPORTED_CRITERIA:
            raise ValueError("criteria must contain the closed criterion set in order")
        if len(self.accepted_turn_ids) != len(set(self.accepted_turn_ids)):
            raise ValueError("accepted turn IDs must be unique")
        return self


class ProposedCriterion(FrozenRequirementModel):
    criterion: CriterionType
    value: Any
    status: Literal[ValueStatus.CONFIRMED, ValueStatus.AMBIGUOUS]
    kind: RequirementKind = RequirementKind.UNSPECIFIED
    action: ProposalAction = ProposalAction.SET
    source_turn_id: str = Field(max_length=MAX_IDENTIFIER_LENGTH)
    source_turn_revision: int = Field(ge=1)
    explanation: str = Field(max_length=MAX_EXPLANATION_LENGTH)

    @field_validator("source_turn_id", "explanation")
    @classmethod
    def non_blank(cls, value: str) -> str:
        return _clean_bounded(value, "proposal provenance", MAX_EXPLANATION_LENGTH)

    @model_validator(mode="after")
    def validate_value_and_classification(self) -> ProposedCriterion:
        object.__setattr__(
            self, "value", validate_criterion_value(self.criterion, self.value)
        )
        if self.status == ValueStatus.AMBIGUOUS and self.action != ProposalAction.SET:
            raise ValueError("ambiguous proposal cannot supersede or resolve")
        return self


class LLMProposalEnvelope(FrozenRequirementModel):
    turn_id: str = Field(max_length=MAX_IDENTIFIER_LENGTH)
    turn_revision: int = Field(ge=1)
    proposals: tuple[ProposedCriterion, ...] = ()
    unsupported_claims: tuple[UnsupportedClaim, ...] = ()

    @field_validator("turn_id")
    @classmethod
    def non_blank(cls, value: str) -> str:
        return _clean_bounded(value, "turn_id", MAX_IDENTIFIER_LENGTH)

    @model_validator(mode="after")
    def provenance_matches_envelope(self) -> LLMProposalEnvelope:
        seen: set[CriterionType] = set()
        for proposal in self.proposals:
            if (proposal.source_turn_id, proposal.source_turn_revision) != (
                self.turn_id,
                self.turn_revision,
            ):
                raise ValueError("proposal provenance must match envelope turn")
            if proposal.criterion in seen:
                raise ValueError("a turn may propose each criterion at most once")
            seen.add(proposal.criterion)
        if any(item.source_turn_id != self.turn_id for item in self.unsupported_claims):
            raise ValueError("unsupported claim provenance must match envelope turn")
        if any(
            item.source_turn_revision != self.turn_revision
            for item in self.unsupported_claims
        ):
            raise ValueError("unsupported claim revision must match envelope turn")
        return self


class RequirementTurn(FrozenRequirementModel):
    conversation_id: str = Field(max_length=MAX_IDENTIFIER_LENGTH)
    turn_id: str = Field(max_length=MAX_IDENTIFIER_LENGTH)
    turn_revision: int = Field(ge=1)
    prior_state_revision: int = Field(ge=0)
    user_text: str = Field(default="", max_length=4000, repr=False)

    @field_validator("conversation_id", "turn_id")
    @classmethod
    def non_blank(cls, value: str) -> str:
        return _clean_bounded(value, "turn identity", MAX_IDENTIFIER_LENGTH)


class IntentCriterion(FrozenRequirementModel):
    criterion: CriterionType
    value: Any
    source_turn_id: str
    source_turn_revision: int = Field(ge=1)
    source_state_revision: int = Field(ge=1)
    explanation: str = Field(max_length=MAX_EXPLANATION_LENGTH)

    @model_validator(mode="after")
    def validate_handoff_value(self) -> IntentCriterion:
        object.__setattr__(
            self, "value", validate_criterion_value(self.criterion, self.value)
        )
        _clean_bounded(self.source_turn_id, "source_turn_id", MAX_IDENTIFIER_LENGTH)
        _clean_bounded(self.explanation, "explanation", MAX_EXPLANATION_LENGTH)
        return self


class SearchIntent(FrozenRequirementModel):
    conversation_id: str
    state_revision: int = Field(ge=1)
    hard_constraints: tuple[IntentCriterion, ...]
    soft_preferences: tuple[IntentCriterion, ...]
    unresolved_information: tuple[CriterionType, ...]
    rule_set_version: Literal["spec-006-v1"] = RULE_SET_VERSION

    @model_validator(mode="after")
    def unique_and_boundary_safe(self) -> SearchIntent:
        all_items = self.hard_constraints + self.soft_preferences
        keys = [item.criterion for item in all_items]
        if len(keys) != len(set(keys)):
            raise ValueError("SearchIntent criteria must be unique")
        return self


class TransitionResult(FrozenRequirementModel):
    state: RequirementState
    next_question: str | None = Field(default=None, max_length=240)
    search_intent: SearchIntent | None = None

    @model_validator(mode="after")
    def status_matches_output(self) -> TransitionResult:
        if self.state.status == ProductStatus.READY:
            if self.search_intent is None or self.next_question is not None:
                raise ValueError("ready result requires only a SearchIntent")
        elif self.search_intent is not None or not self.next_question:
            raise ValueError("collecting result requires only a next question")
        return self


def initial_requirement_state(conversation_id: str) -> RequirementState:
    return RequirementState(
        conversation_id=conversation_id,
        state_revision=0,
        last_turn_revision=0,
        criteria=tuple(CriterionEntry(criterion=item) for item in SUPPORTED_CRITERIA),
        unresolved_fields=(
            CriterionType.MONTHLY_RENT_SGD,
            CriterionType.TARGET_LOCATION,
            CriterionType.COMMUTE_ANCHOR,
        ),
        readiness_explanation="A hard maximum rent and a location or commute anchor are required.",
    )


def canonical_digest(model: BaseModel) -> str:
    payload = model.model_dump_json(exclude_none=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from api.domain.normalization import FieldStatus

RULE_SET_VERSION = "spec-004-v1"
SEARCH_RULE_SET_VERSION = "m05-search-v1"
SUPPORTED_RULE_SET_VERSIONS = {RULE_SET_VERSION, SEARCH_RULE_SET_VERSION}


class ScreeningModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CriterionKind(StrEnum):
    HARD = "HARD"
    SOFT = "SOFT"


class CriterionType(StrEnum):
    MAX_MONTHLY_RENT_SGD = "maximum_monthly_rent_sgd"
    MIN_BEDROOMS = "minimum_bedroom_count"
    MIN_BATHROOMS = "minimum_bathroom_count"
    MIN_FLOOR_AREA_SQFT = "minimum_floor_area_sqft"
    ACCEPTED_FURNISHED_STATUSES = "accepted_furnished_statuses"
    LATEST_AVAILABILITY_DATE = "latest_acceptable_availability_date"
    MIN_MAX_OCCUPANTS = "minimum_supported_occupants"
    ACCEPTED_PROPERTY_TYPES = "accepted_property_types"


class DecisionStatus(StrEnum):
    HARD_PASS = "HARD_PASS"
    HARD_FAIL = "HARD_FAIL"
    SOFT_MATCH = "SOFT_MATCH"
    SOFT_MISS = "SOFT_MISS"
    UNKNOWN = "UNKNOWN"
    UNSUPPORTED = "UNSUPPORTED"


class HardOutcome(StrEnum):
    HARD_PASS = "HARD_PASS"
    HARD_FAIL = "HARD_FAIL"
    UNKNOWN = "UNKNOWN"
    NO_HARD_CRITERIA = "NO_HARD_CRITERIA"


class ReasonCode(StrEnum):
    SATISFIED = "CRITERION_SATISFIED"
    NOT_SATISFIED = "CRITERION_NOT_SATISFIED"
    MISSING_VALID_EVIDENCE = "MISSING_VALID_EVIDENCE"
    UNSUPPORTED_CRITERION = "UNSUPPORTED_CRITERION"


SUPPORTED_RULES: dict[str, tuple[str, str, str]] = {
    CriterionType.MAX_MONTHLY_RENT_SGD: (
        "monthly_rent_sgd",
        "LESS_THAN_OR_EQUAL",
        "screening.maximum_monthly_rent_sgd.v1",
    ),
    CriterionType.MIN_BEDROOMS: (
        "bedrooms",
        "GREATER_THAN_OR_EQUAL",
        "screening.minimum_bedroom_count.v1",
    ),
    CriterionType.MIN_BATHROOMS: (
        "bathrooms",
        "GREATER_THAN_OR_EQUAL",
        "screening.minimum_bathroom_count.v1",
    ),
    CriterionType.MIN_FLOOR_AREA_SQFT: (
        "floor_area_sqft",
        "GREATER_THAN_OR_EQUAL",
        "screening.minimum_floor_area_sqft.v1",
    ),
    CriterionType.ACCEPTED_FURNISHED_STATUSES: (
        "furnished_status",
        "IN",
        "screening.accepted_furnished_statuses.v1",
    ),
    CriterionType.LATEST_AVAILABILITY_DATE: (
        "availability_date",
        "LESS_THAN_OR_EQUAL",
        "screening.latest_acceptable_availability_date.v1",
    ),
    CriterionType.MIN_MAX_OCCUPANTS: (
        "max_occupants",
        "GREATER_THAN_OR_EQUAL",
        "screening.minimum_supported_occupants.v1",
    ),
    CriterionType.ACCEPTED_PROPERTY_TYPES: (
        "property_type",
        "IN",
        "screening.accepted_property_types.v1",
    ),
}
FURNISHED_STATUSES = {"furnished", "partially_furnished", "unfurnished"}
PROPERTY_TYPES = {"condominium", "apartment", "hdb_block", "landed", "other"}


ROOM_BOOLEAN_RULES = {
    "landlord_resident",
    "private_bathroom",
    "utilities_included",
    "cooking_allowed",
    "two_occupants_allowed",
}
SUPPORTED_RULES.update(
    {field: (field, "EQUAL", f"screening.{field}.v1") for field in ROOM_BOOLEAN_RULES}
)
SUPPORTED_RULES["maximum_two_occupant_monthly_rent_sgd"] = (
    "two_occupant_rent_sgd",
    "LESS_THAN_OR_EQUAL",
    "screening.two_occupant_rent.v1",
)


def _decimal(value: Any, field_name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{field_name} must be a non-negative decimal")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError(f"{field_name} must be a non-negative decimal") from error
    if not result.is_finite() or result < 0:
        raise ValueError(f"{field_name} must be a non-negative decimal")
    return result


class ScreeningCriterion(ScreeningModel):
    criterion_id: str = Field(min_length=1)
    kind: CriterionKind
    type: str = Field(min_length=1)
    target: Any

    @field_validator("criterion_id", "type")
    @classmethod
    def reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be blank")
        return value

    @model_validator(mode="after")
    def validate_supported_target(self) -> "ScreeningCriterion":
        if self.type not in SUPPORTED_RULES:
            return self
        if self.type in ROOM_BOOLEAN_RULES:
            if type(self.target) is not bool:
                raise ValueError("room fact target must be a boolean")
            return self
        if self.type in {
            CriterionType.MIN_BEDROOMS,
            CriterionType.MIN_MAX_OCCUPANTS,
        }:
            value = _decimal(self.target, "target")
            if value != value.to_integral():
                raise ValueError("bedroom target must be a non-negative integer")
            self.target = int(value)
        elif self.type in {
            CriterionType.MAX_MONTHLY_RENT_SGD,
            "maximum_two_occupant_monthly_rent_sgd",
            CriterionType.MIN_BATHROOMS,
            CriterionType.MIN_FLOOR_AREA_SQFT,
        }:
            self.target = _decimal(self.target, "target")
        elif self.type in {
            CriterionType.ACCEPTED_FURNISHED_STATUSES,
            CriterionType.ACCEPTED_PROPERTY_TYPES,
        }:
            if not isinstance(self.target, (list, tuple)) or not self.target:
                raise ValueError("accepted furnished statuses must be a non-empty set")
            values = tuple(self.target)
            allowed = (
                FURNISHED_STATUSES
                if self.type == CriterionType.ACCEPTED_FURNISHED_STATUSES
                else PROPERTY_TYPES
            )
            if any(
                not isinstance(item, str) or item not in allowed for item in values
            ) or len(values) != len(set(values)):
                raise ValueError("accepted values must be unique canonical values")
            self.target = values
        else:
            if isinstance(self.target, str):
                try:
                    self.target = date.fromisoformat(self.target)
                except ValueError as error:
                    raise ValueError(
                        "availability target must be an ISO date"
                    ) from error
            if isinstance(self.target, datetime) or not isinstance(self.target, date):
                raise ValueError("availability target must be a date")
        return self


class ScreeningEvidence(ScreeningModel):
    field: str
    normalized_value: Any = None
    field_status: FieldStatus
    normalization_provenance_reference: str
    authority: Literal["source_filter", "current_party", "source_fact", "legacy_unqualified"] = "legacy_unqualified"

    @model_validator(mode="after")
    def enforce_status_value(self) -> "ScreeningEvidence":
        if self.field_status == FieldStatus.PRESENT and self.normalized_value is None:
            raise ValueError("present evidence requires a normalized value")
        if (
            self.field_status != FieldStatus.PRESENT
            and self.normalized_value is not None
        ):
            raise ValueError("non-present evidence cannot contain a normalized value")
        return self


class ListingSnapshot(ScreeningModel):
    listing_id: UUID
    observation_id: UUID
    evidence: dict[str, ScreeningEvidence]

    @model_validator(mode="after")
    def require_typed_canonical_values(self) -> "ListingSnapshot":
        expected_types = {
            "monthly_rent_sgd": Decimal,
            "bedrooms": int,
            "bathrooms": Decimal,
            "floor_area_sqft": Decimal,
            "furnished_status": str,
            "availability_date": date,
            "max_occupants": int,
            "property_type": str,
            "two_occupant_rent_sgd": Decimal,
            **dict.fromkeys(ROOM_BOOLEAN_RULES, bool),
        }
        for field, expected in expected_types.items():
            item = self.evidence.get(field)
            if item is None or item.field_status != FieldStatus.PRESENT:
                continue
            value = item.normalized_value
            invalid_date = field == "availability_date" and isinstance(value, datetime)
            if (
                (isinstance(value, bool) and expected is not bool)
                or invalid_date
                or not isinstance(value, expected)
            ):
                raise TypeError(f"present {field} evidence must use its canonical type")
            if field == "furnished_status" and value not in FURNISHED_STATUSES:
                raise ValueError(
                    "present furnishing evidence must be a canonical value"
                )
            if field == "property_type" and value not in PROPERTY_TYPES:
                raise ValueError("present property type evidence must be canonical")
        return self


class ScreenListingRequest(ScreeningModel):
    listing_id: UUID
    observation_id: UUID
    criteria: tuple[ScreeningCriterion, ...]
    rule_set_version: str = RULE_SET_VERSION

    @model_validator(mode="after")
    def reject_duplicate_ids(self) -> "ScreenListingRequest":
        ids = [criterion.criterion_id for criterion in self.criteria]
        if len(ids) != len(set(ids)):
            raise ValueError("criterion IDs must be unique")
        if self.rule_set_version not in SUPPORTED_RULE_SET_VERSIONS:
            raise ValueError(
                f"unsupported screening rule-set version: {self.rule_set_version}"
            )
        return self


class CriterionDecision(ScreeningModel):
    criterion_id: str
    kind: CriterionKind
    type: str
    operator: str
    target: Any
    status: DecisionStatus
    rule_id: str
    rule_set_version: str
    listing_id: UUID
    observation_id: UUID
    evidence: ScreeningEvidence
    reason_code: ReasonCode
    explanation: str


class SoftSummary(ScreeningModel):
    match_count: int = 0
    miss_count: int = 0
    unknown_count: int = 0
    unsupported_count: int = 0


class ScreeningResult(ScreeningModel):
    listing_id: UUID
    observation_id: UUID
    rule_set_version: str
    decisions: tuple[CriterionDecision, ...]
    overall_hard_outcome: HardOutcome
    soft_summary: SoftSummary
    comparison_scope: Literal["source_filter", "current_party", "legacy_unqualified"] = "legacy_unqualified"


def _comparison(criterion_type: str, value: Any, target: Any) -> bool:
    if criterion_type in ROOM_BOOLEAN_RULES:
        return value is target
    if criterion_type in {
        CriterionType.MAX_MONTHLY_RENT_SGD,
        "maximum_two_occupant_monthly_rent_sgd",
    }:
        return Decimal(value) <= target
    if criterion_type in {
        CriterionType.MIN_BEDROOMS,
        CriterionType.MIN_BATHROOMS,
        CriterionType.MIN_FLOOR_AREA_SQFT,
        CriterionType.MIN_MAX_OCCUPANTS,
    }:
        return Decimal(value) >= Decimal(target)
    if criterion_type in {
        CriterionType.ACCEPTED_FURNISHED_STATUSES,
        CriterionType.ACCEPTED_PROPERTY_TYPES,
    }:
        return value in target
    return value <= target


def evaluate_listing_screening(
    request: ScreenListingRequest, snapshot: ListingSnapshot, *, candidate_assessment=None,
    comparison_scope: Literal["source_filter", "current_party", "legacy_unqualified"] = "source_filter",
) -> ScreeningResult:
    if (request.listing_id, request.observation_id) != (
        snapshot.listing_id,
        snapshot.observation_id,
    ):
        raise ValueError(
            "snapshot identities do not match the requested listing observation"
        )

    decisions: list[CriterionDecision] = []
    for criterion in request.criteria:
        supported = SUPPORTED_RULES.get(criterion.type)
        if supported is None:
            unresolved = {
                "move_in.date_range": "已保留入住窗口；房源可租起日不证明能预留到该窗口，须核实该时段的实际空房与预留安排。",
                "transit.mrt": "MRT 要求待确认：尚无与该要求绑定的可验证距离或步行证据。",
                "commute.max_minutes": "通勤要求待确认：尚无与该要求的目的地和出行时刻绑定的验证结果。",
                "lease.term": "租期要求待确认：已记录你的租期，但当前房源尚无可验证的租约期限依据。",
                "furnishing": "家具要求待确认：该表达无法可靠对应到全家具、部分家具或无家具。",
            }
            evidence = ScreeningEvidence(
                field=criterion.type if criterion.type in unresolved else "unsupported",
                field_status=FieldStatus.MISSING,
                normalization_provenance_reference="not_applicable",
            )
            decisions.append(
                CriterionDecision(
                    **criterion.model_dump(),
                    operator="UNSUPPORTED",
                    status=DecisionStatus.UNSUPPORTED,
                    rule_id="screening.unsupported_criterion.v1",
                    rule_set_version=request.rule_set_version,
                    listing_id=snapshot.listing_id,
                    observation_id=snapshot.observation_id,
                    evidence=evidence,
                    reason_code=ReasonCode.UNSUPPORTED_CRITERION,
                    explanation=unresolved.get(
                        criterion.type,
                        f"Criterion type {criterion.type!r} is not supported by {request.rule_set_version}.",
                    ),
                )
            )
            continue

        field, operator, rule_id = supported
        try:
            evidence = snapshot.evidence[field]
        except KeyError as error:
            raise ValueError(
                f"snapshot is missing evidence classification for {field}"
            ) from error
        if evidence.field != field:
            raise ValueError(f"snapshot evidence key does not match field {field}")
        if criterion.type in {CriterionType.MAX_MONTHLY_RENT_SGD, "maximum_two_occupant_monthly_rent_sgd"}:
            if comparison_scope == "current_party":
                from api.domain.rental_decision import ASSESSMENT_POLICY_VERSION
                qualified = (getattr(candidate_assessment, "qualified_monthly_price", None)
                    if getattr(candidate_assessment, "assessment_policy_version", None) == ASSESSMENT_POLICY_VERSION
                    and str(getattr(candidate_assessment, "listing_id", "")) == str(snapshot.listing_id)
                    and str(getattr(candidate_assessment, "observation_id", "")) == str(snapshot.observation_id)
                    else None)
                evidence = ScreeningEvidence(field=field,
                    normalized_value=qualified.amount if qualified else None,
                    field_status=FieldStatus.PRESENT if qualified else FieldStatus.MISSING,
                    normalization_provenance_reference=getattr(candidate_assessment, "assessment_identity", None) or "assessment:unavailable",
                    authority="current_party")
            else:
                evidence = evidence.model_copy(update={"authority": "source_filter"})
        if evidence.field_status != FieldStatus.PRESENT:
            status = DecisionStatus.UNKNOWN
            reason = ReasonCode.MISSING_VALID_EVIDENCE
            explanation = (
                "家具要求待确认：房源缺少可验证的家具配置。"
                if field == "furnished_status"
                else f"Cannot evaluate {field}: canonical evidence status is "
                f"{evidence.field_status.value}."
            )
        else:
            satisfied = _comparison(
                criterion.type, evidence.normalized_value, criterion.target
            )
            status = (
                (
                    DecisionStatus.HARD_PASS
                    if criterion.kind == CriterionKind.HARD
                    else DecisionStatus.SOFT_MATCH
                )
                if satisfied
                else (
                    DecisionStatus.HARD_FAIL
                    if criterion.kind == CriterionKind.HARD
                    else DecisionStatus.SOFT_MISS
                )
            )
            reason = ReasonCode.SATISFIED if satisfied else ReasonCode.NOT_SATISFIED
            relation = "satisfies" if satisfied else "does not satisfy"
            explanation = (
                f"Canonical {field} value {evidence.normalized_value} {relation} "
                f"{operator} target {criterion.target}."
            )
        decisions.append(
            CriterionDecision(
                **criterion.model_dump(),
                operator=operator,
                status=status,
                rule_id=rule_id,
                rule_set_version=request.rule_set_version,
                listing_id=snapshot.listing_id,
                observation_id=snapshot.observation_id,
                evidence=evidence,
                reason_code=reason,
                explanation=explanation,
            )
        )

    hard = [item.status for item in decisions if item.kind == CriterionKind.HARD]
    if not hard:
        outcome = HardOutcome.NO_HARD_CRITERIA
    elif DecisionStatus.HARD_FAIL in hard:
        outcome = HardOutcome.HARD_FAIL
    elif any(
        item in {DecisionStatus.UNKNOWN, DecisionStatus.UNSUPPORTED} for item in hard
    ):
        outcome = HardOutcome.UNKNOWN
    else:
        outcome = HardOutcome.HARD_PASS
    soft = [item.status for item in decisions if item.kind == CriterionKind.SOFT]
    return ScreeningResult(
        comparison_scope=comparison_scope,
        listing_id=snapshot.listing_id,
        observation_id=snapshot.observation_id,
        rule_set_version=request.rule_set_version,
        decisions=tuple(decisions),
        overall_hard_outcome=outcome,
        soft_summary=SoftSummary(
            match_count=soft.count(DecisionStatus.SOFT_MATCH),
            miss_count=soft.count(DecisionStatus.SOFT_MISS),
            unknown_count=soft.count(DecisionStatus.UNKNOWN),
            unsupported_count=soft.count(DecisionStatus.UNSUPPORTED),
        ),
    )

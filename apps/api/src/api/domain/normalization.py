from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any, Literal
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from api.domain.listings import utc_datetime

RULE_SET_VERSION = "spec-002-v1"
SUPPORTED_FIELDS = (
    "property_address",
    "unit_text",
    "monthly_rent_sgd",
    "bedrooms",
    "bathrooms",
    "floor_area_sqft",
    "furnished_status",
    "availability_date",
    "availability_text",
    "max_occupants",
    "landlord_resident",
    "two_occupants_allowed",
    "two_occupant_rent_sgd",
    "utilities_included",
    "cooking_allowed",
    "private_bathroom",
    "property_type",
    "listing_url",
    "title",
    "description",
)


class NormalizationModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FieldStatus(StrEnum):
    PRESENT = "PRESENT"
    MISSING = "MISSING"
    AMBIGUOUS = "AMBIGUOUS"
    INVALID = "INVALID"


class OverallOutcome(StrEnum):
    RECORDED = "RECORDED"
    REJECTED = "REJECTED"


class RawRent(NormalizationModel):
    amount: Any = None
    currency: str | None = None
    period: str | None = None


class RawArea(NormalizationModel):
    value: Any = None
    unit: str | None = None


class RawListingFields(NormalizationModel):
    property_address: Any = None
    unit_text: Any = None
    monthly_rent_sgd: RawRent | Any = None
    bedrooms: Any = None
    bathrooms: Any = None
    floor_area_sqft: RawArea | Any = None
    furnished_status: Any = None
    availability_date: Any = None
    availability_text: Any = None
    max_occupants: Any = None
    landlord_resident: Any = None
    two_occupants_allowed: Any = None
    two_occupant_rent_sgd: RawRent | Any = None
    utilities_included: Any = None
    cooking_allowed: Any = None
    private_bathroom: Any = None
    property_type: Any = None
    listing_url: Any = None
    title: Any = None
    description: Any = None


class NormalizeListingRequest(NormalizationModel):
    source_id: UUID
    source_provenance: Literal["approved", "user_provided"]
    external_listing_id: str | None = None
    observed_at: datetime
    fields: RawListingFields
    existing_property_id: UUID | None = None
    existing_unit_id: UUID | None = None
    existing_listing_id: UUID | None = None

    @field_validator("external_listing_id")
    @classmethod
    def clean_external_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("external_listing_id must not be blank")
        return cleaned

    @model_validator(mode="after")
    def normalize_time(self) -> "NormalizeListingRequest":
        self.observed_at = utc_datetime(self.observed_at)
        return self


class ValidationIssue(NormalizationModel):
    code: str
    field: str | None = None


class FieldResult(NormalizationModel):
    status: FieldStatus
    value: Any = None
    source_fields: tuple[str, ...]
    rule_id: str
    issue_code: str | None = None


class DeterministicNormalization(NormalizationModel):
    rule_set_version: str = RULE_SET_VERSION
    fields: dict[str, FieldResult]
    issues: tuple[ValidationIssue, ...]

    @model_validator(mode="after")
    def require_exact_surface(self) -> "DeterministicNormalization":
        if tuple(self.fields) != SUPPORTED_FIELDS:
            raise ValueError("every supported field must be classified exactly once")
        return self


class IdentitySelection(NormalizationModel):
    property_id: UUID | None = None
    unit_id: UUID | None = None
    listing_id: UUID | None = None
    property_decision: Literal["existing", "created", "none"] = "none"
    unit_decision: Literal["existing", "created", "none"] = "none"
    listing_decision: Literal["existing", "created", "none"] = "none"
    entity_resolution_claimed: Literal[False] = False


class NormalizeListingResult(NormalizationModel):
    outcome: OverallOutcome
    source_id: UUID
    source_provenance: Literal["approved", "user_provided"]
    observation_id: UUID | None = None
    normalization: DeterministicNormalization
    identity: IdentitySelection
    request_issues: tuple[ValidationIssue, ...] = ()


def _missing_or_invalid_text(field: str, raw: Any) -> FieldResult | None:
    rule = f"{field}.trimmed_text.v1"
    if raw is None:
        return FieldResult(
            status=FieldStatus.MISSING, source_fields=(field,), rule_id=rule
        )
    if not isinstance(raw, str):
        return _invalid(field, rule, f"{field.upper()}.INVALID_TYPE")
    if not raw.strip():
        return FieldResult(
            status=FieldStatus.MISSING, source_fields=(field,), rule_id=rule
        )
    return None


def _invalid(field: str, rule: str, code: str) -> FieldResult:
    return FieldResult(
        status=FieldStatus.INVALID,
        source_fields=(field,),
        rule_id=rule,
        issue_code=code,
    )


def _text(field: str, raw: Any) -> FieldResult:
    early = _missing_or_invalid_text(field, raw)
    if early:
        return early
    return FieldResult(
        status=FieldStatus.PRESENT,
        value=raw.strip(),
        source_fields=(field,),
        rule_id=f"{field}.trimmed_text.v1",
    )


def _number(field: str, raw: Any, *, integer: bool = False) -> FieldResult:
    rule = f"{field}.non_negative_{'integer' if integer else 'decimal'}.v1"
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return FieldResult(
            status=FieldStatus.MISSING, source_fields=(field,), rule_id=rule
        )
    if isinstance(raw, bool):
        return _invalid(field, rule, f"{field.upper()}.INVALID_TYPE")
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, AttributeError):
        return _invalid(field, rule, f"{field.upper()}.INVALID_FORMAT")
    if not value.is_finite() or value < 0 or (integer and value != value.to_integral()):
        return _invalid(field, rule, f"{field.upper()}.OUT_OF_RANGE")
    normalized: int | Decimal = int(value) if integer else value
    return FieldResult(
        status=FieldStatus.PRESENT,
        value=normalized,
        source_fields=(field,),
        rule_id=rule,
    )


def _positive_integer(field: str, raw: Any) -> FieldResult:
    result = _number(field, raw, integer=True)
    result.rule_id = f"{field}.positive_integer.v1"
    if result.status == FieldStatus.PRESENT and result.value < 1:
        return _invalid(field, result.rule_id, f"{field.upper()}.OUT_OF_RANGE")
    return result


def _rent(
    raw: Any,
    approved_source: bool,
    *,
    field: str = "monthly_rent_sgd",
    positive: bool = False,
) -> FieldResult:
    rule = f"{field}.explicit_sgd_monthly.v1"
    if raw is None:
        return FieldResult(
            status=FieldStatus.MISSING, source_fields=(field,), rule_id=rule
        )
    if isinstance(raw, RawRent):
        amount, currency, period = raw.amount, raw.currency, raw.period
    else:
        amount, currency, period = raw, None, None
    if currency is None and approved_source:
        currency = "SGD"
    if period is None and approved_source:
        period = "month"
    if currency is None or period is None:
        return FieldResult(
            status=FieldStatus.AMBIGUOUS,
            source_fields=(field,),
            rule_id=rule,
            issue_code=f"{field.upper()}.AMBIGUOUS_UNIT",
        )
    if currency.strip().upper() != "SGD" or period.strip().lower() not in {
        "month",
        "monthly",
        "pcm",
    }:
        return FieldResult(
            status=FieldStatus.AMBIGUOUS,
            source_fields=(field,),
            rule_id=rule,
            issue_code=f"{field.upper()}.UNSUPPORTED_UNIT",
        )
    result = _number(field, amount)
    result.rule_id = rule
    if positive and result.status == FieldStatus.PRESENT and result.value <= 0:
        return _invalid(field, rule, f"{field.upper()}.OUT_OF_RANGE")
    return result


def _boolean(field: str, raw: Any) -> FieldResult:
    rule = f"{field}.explicit_boolean.v1"
    if raw is None:
        return FieldResult(
            status=FieldStatus.MISSING, source_fields=(field,), rule_id=rule
        )
    if type(raw) is not bool:
        return _invalid(field, rule, f"{field.upper()}.INVALID_TYPE")
    return FieldResult(
        status=FieldStatus.PRESENT,
        value=raw,
        source_fields=(field,),
        rule_id=rule,
    )


def _area(raw: Any) -> FieldResult:
    field = "floor_area_sqft"
    rule = "floor_area_sqft.explicit_square_feet.v1"
    if raw is None:
        return FieldResult(
            status=FieldStatus.MISSING, source_fields=(field,), rule_id=rule
        )
    if isinstance(raw, RawArea):
        if raw.unit is None:
            return FieldResult(
                status=FieldStatus.AMBIGUOUS,
                source_fields=(field,),
                rule_id=rule,
                issue_code="FLOOR_AREA_SQFT.AMBIGUOUS_UNIT",
            )
        if raw.unit.strip().lower() not in {"sqft", "sq ft", "ft2", "ft²"}:
            return FieldResult(
                status=FieldStatus.AMBIGUOUS,
                source_fields=(field,),
                rule_id=rule,
                issue_code="FLOOR_AREA_SQFT.UNSUPPORTED_UNIT",
            )
        raw = raw.value
    else:
        return FieldResult(
            status=FieldStatus.AMBIGUOUS,
            source_fields=(field,),
            rule_id=rule,
            issue_code="FLOOR_AREA_SQFT.AMBIGUOUS_UNIT",
        )
    result = _number(field, raw)
    result.rule_id = rule
    return result


def _furnished(raw: Any) -> FieldResult:
    field = "furnished_status"
    rule = "furnished_status.closed_vocabulary.v1"
    early = _missing_or_invalid_text(field, raw)
    if early:
        early.rule_id = rule
        return early
    vocabulary = {
        "furnished": "furnished",
        "fully furnished": "furnished",
        "partial": "partially_furnished",
        "partially furnished": "partially_furnished",
        "unfurnished": "unfurnished",
    }
    value = vocabulary.get(raw.strip().lower())
    if value is None:
        return FieldResult(
            status=FieldStatus.AMBIGUOUS,
            source_fields=(field,),
            rule_id=rule,
            issue_code="FURNISHED_STATUS.UNRECOGNIZED",
        )
    return FieldResult(
        status=FieldStatus.PRESENT,
        value=value,
        source_fields=(field,),
        rule_id=rule,
    )


def _property_type(raw: Any) -> FieldResult:
    field = "property_type"
    rule = "property_type.closed_vocabulary.v1"
    early = _missing_or_invalid_text(field, raw)
    if early:
        early.rule_id = rule
        return early
    vocabulary = {
        "condo": "condominium",
        "condominium": "condominium",
        "apartment": "apartment",
        "hdb": "hdb_block",
        "hdb block": "hdb_block",
        "landed": "landed",
        "landed house": "landed",
        "other": "other",
    }
    value = vocabulary.get(raw.strip().lower())
    if value is None:
        return FieldResult(
            status=FieldStatus.AMBIGUOUS,
            source_fields=(field,),
            rule_id=rule,
            issue_code="PROPERTY_TYPE.UNRECOGNIZED",
        )
    return FieldResult(
        status=FieldStatus.PRESENT,
        value=value,
        source_fields=(field,),
        rule_id=rule,
    )


def _date(raw: Any) -> FieldResult:
    field = "availability_date"
    rule = "availability_date.iso_date.v1"
    if raw is None or raw == "":
        return FieldResult(
            status=FieldStatus.MISSING, source_fields=(field,), rule_id=rule
        )
    if isinstance(raw, datetime):
        return _invalid(field, rule, "AVAILABILITY_DATE.INVALID_FORMAT")
    try:
        value = raw if isinstance(raw, date) else date.fromisoformat(raw)
    except (TypeError, ValueError):
        return _invalid(field, rule, "AVAILABILITY_DATE.INVALID_FORMAT")
    return FieldResult(
        status=FieldStatus.PRESENT,
        value=value,
        source_fields=(field,),
        rule_id=rule,
    )


def _url(raw: Any) -> FieldResult:
    field = "listing_url"
    rule = "listing_url.absolute_http.v1"
    early = _missing_or_invalid_text(field, raw)
    if early:
        early.rule_id = rule
        return early
    try:
        parsed = urlsplit(raw.strip())
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError
        value = urlunsplit((parsed.scheme.lower(), parsed.netloc, parsed.path, parsed.query, ""))
    except (TypeError, ValueError):
        return _invalid(field, rule, "LISTING_URL.INVALID_FORMAT")
    return FieldResult(
        status=FieldStatus.PRESENT,
        value=value,
        source_fields=(field,),
        rule_id=rule,
    )


def normalize_fields(
    raw: RawListingFields, *, approved_source_contract: bool
) -> DeterministicNormalization:
    fields = {
        "property_address": _text("property_address", raw.property_address),
        "unit_text": _text("unit_text", raw.unit_text),
        "monthly_rent_sgd": _rent(
            raw.monthly_rent_sgd, approved_source_contract
        ),
        "bedrooms": _number("bedrooms", raw.bedrooms, integer=True),
        "bathrooms": _number("bathrooms", raw.bathrooms),
        "floor_area_sqft": _area(raw.floor_area_sqft),
        "furnished_status": _furnished(raw.furnished_status),
        "availability_date": _date(raw.availability_date),
        "availability_text": _text("availability_text", raw.availability_text),
        "max_occupants": _positive_integer("max_occupants", raw.max_occupants),
        "landlord_resident": _boolean("landlord_resident", raw.landlord_resident),
        "two_occupants_allowed": _boolean(
            "two_occupants_allowed", raw.two_occupants_allowed
        ),
        "two_occupant_rent_sgd": _rent(
            raw.two_occupant_rent_sgd,
            approved_source_contract,
            field="two_occupant_rent_sgd",
            positive=True,
        ),
        "utilities_included": _boolean("utilities_included", raw.utilities_included),
        "cooking_allowed": _boolean("cooking_allowed", raw.cooking_allowed),
        "private_bathroom": _boolean("private_bathroom", raw.private_bathroom),
        "property_type": _property_type(raw.property_type),
        "listing_url": _url(raw.listing_url),
        "title": _text("title", raw.title),
        "description": _text("description", raw.description),
    }
    issues = tuple(
        ValidationIssue(code=result.issue_code, field=field)
        for field, result in fields.items()
        if result.issue_code is not None
    )
    return DeterministicNormalization(fields=fields, issues=issues)

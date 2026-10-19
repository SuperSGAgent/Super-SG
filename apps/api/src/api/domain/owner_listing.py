"""Validated owner inputs and deterministic submission identities (SPEC-034)."""

import hashlib
import json
import unicodedata
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from api.domain.normalization import RawArea, RawListingFields, RawRent

FINGERPRINT_VERSION = "owner-intake-v2"
LEGACY_FINGERPRINT_VERSION = "owner-intake-v1"
NEW_OWNER_FACT_FIELDS = (
    "landlord_resident",
    "two_occupants_allowed",
    "two_occupant_rent_sgd",
    "utilities_included",
    "cooking_allowed",
    "private_bathroom",
)
Rent = Annotated[
    Decimal, Field(gt=0, max_digits=12, decimal_places=2, allow_inf_nan=False)
]
Bathrooms = Annotated[
    Decimal, Field(ge=0, max_digits=3, decimal_places=1, allow_inf_nan=False)
]
Area = Annotated[
    Decimal, Field(ge=0, max_digits=10, decimal_places=2, allow_inf_nan=False)
]
RentalMode = Literal["whole_unit", "shared"]


class OwnerModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OwnerDraft(OwnerModel):
    """Partial model proposal; unknown facts have no fabricated defaults."""

    title: str | None = Field(default=None, max_length=200)
    address: str | None = Field(default=None, min_length=1, max_length=500)
    rental_mode: RentalMode | None = None
    property_type: (
        Literal["condominium", "apartment", "hdb_block", "landed", "other"] | None
    ) = None
    monthly_rent_sgd: Rent | None = None
    bedrooms: int | None = Field(default=None, ge=0, le=32767, strict=True)
    max_occupants: int | None = Field(default=None, ge=1, le=99, strict=True)
    bathrooms: Bathrooms | None = None
    area_sqft: Area | None = None
    available_from: date | None = None
    furnishing: Literal["furnished", "partially_furnished", "unfurnished"] | None = None
    lease_term: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=4000)
    landlord_resident: bool | None = Field(default=None, strict=True)
    two_occupants_allowed: bool | None = Field(default=None, strict=True)
    two_occupant_rent_sgd: Rent | None = None
    utilities_included: bool | None = Field(default=None, strict=True)
    cooking_allowed: bool | None = Field(default=None, strict=True)
    private_bathroom: bool | None = Field(default=None, strict=True)

    @field_validator("title", "address", "lease_term", "description", mode="before")
    @classmethod
    def clean_text(cls, value, info):
        if not isinstance(value, str):
            return value
        value = unicodedata.normalize("NFC", value).strip()
        return value if value or info.field_name == "address" else None

    @field_validator(
        "monthly_rent_sgd",
        "two_occupant_rent_sgd",
        "bathrooms",
        "area_sqft",
        mode="before",
    )
    @classmethod
    def reject_boolean_numbers(cls, value):
        if isinstance(value, bool):
            raise PydanticCustomError("number_type", "a numeric value is required")
        return value

    @field_validator("available_from", mode="before")
    @classmethod
    def date_only(cls, value):
        if (
            value is not None
            and type(value) is not date
            and (not isinstance(value, str) or len(value) != 10)
        ):
            raise ValueError("use a YYYY-MM-DD date")
        return value

    @field_validator("two_occupant_rent_sgd")
    @classmethod
    def two_person_policy_consistency(cls, value, info):
        if info.data.get("two_occupants_allowed") is False and value is not None:
            raise ValueError(
                "two-person rent conflicts with explicit two-person refusal"
            )
        return value


class OwnerListingDraft(OwnerDraft):
    address: str = Field(min_length=1, max_length=500)
    monthly_rent_sgd: Rent
    rental_mode: RentalMode

    @model_validator(mode="after")
    def display_title(self):
        # The property address is already confirmed; this adds no new fact.
        if self.title is None:
            self.title = self.address[:200]
        return self

    def raw_fields(self) -> RawListingFields:
        return RawListingFields(
            property_address=self.address,
            monthly_rent_sgd=RawRent(
                amount=self.monthly_rent_sgd, currency="SGD", period="month"
            ),
            bedrooms=self.bedrooms,
            max_occupants=self.max_occupants,
            bathrooms=self.bathrooms,
            floor_area_sqft=RawArea(value=self.area_sqft, unit="sqft")
            if self.area_sqft is not None
            else None,
            availability_date=self.available_from,
            furnished_status=self.furnishing,
            property_type=self.property_type,
            title=self.title,
            description=self.description,
            landlord_resident=self.landlord_resident,
            two_occupants_allowed=self.two_occupants_allowed,
            two_occupant_rent_sgd=RawRent(
                amount=self.two_occupant_rent_sgd, currency="SGD", period="month"
            )
            if self.two_occupant_rent_sgd is not None
            else None,
            utilities_included=self.utilities_included,
            cooking_allowed=self.cooking_allowed,
            private_bathroom=self.private_bathroom,
        )


class FinalizeRequest(OwnerModel):
    upload_session_id: UUID
    media_ids: list[UUID] = Field(min_length=1, max_length=20)
    listing: OwnerListingDraft

    @field_validator("media_ids")
    @classmethod
    def unique_media(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("media IDs must be unique")
        return value


class OwnerFieldIssue(OwnerModel):
    field: str
    code: str
    message: str


class OwnerPublishResult(OwnerModel):
    listing_id: UUID
    submission_id: UUID
    media_count: int = Field(ge=0)
    status: Literal["active", "unavailable"] | None
    publication_status: Literal["draft", "published", "archived"]
    outcome: Literal["created", "duplicate"]
    replayed: bool = False


class OwnerIntakeError(Exception):
    def __init__(
        self, code: str, status_code: int, issues: tuple[OwnerFieldIssue, ...] = ()
    ):
        super().__init__(code)
        self.code = code
        self.status_code = status_code
        self.issues = issues


def canonical_value(value):
    if isinstance(value, BaseModel):
        return canonical_value(value.model_dump())
    if isinstance(value, dict):
        return {key: canonical_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [canonical_value(item) for item in value]
    if isinstance(value, Decimal):
        return format(value.normalize(), "f") if value else "0"
    if isinstance(value, (UUID, date)):
        return str(value)
    if isinstance(value, str):
        return " ".join(unicodedata.normalize("NFC", value).split())
    return value


def content_digest(value) -> str:
    encoded = json.dumps(
        canonical_value(value),
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(encoded.encode()).hexdigest()

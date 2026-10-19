from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_INLINE_PAYLOAD_BYTES = 256 * 1024
ListingStatus = Literal["active", "unavailable"]


def utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class DomainModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PropertyCreate(DomainModel):
    name: str = Field(min_length=1)
    property_type: (
        Literal["condominium", "apartment", "hdb_block", "landed", "other"] | None
    ) = None
    address: str | None = None
    postal_code: str | None = None
    latitude: Decimal | None = None
    longitude: Decimal | None = None

    @model_validator(mode="after")
    def require_minimum_identity(self) -> "PropertyCreate":
        if not self.address and not self.postal_code:
            raise ValueError("a property requires an address or postal code")
        return self


class UnitCreate(DomainModel):
    property_id: UUID
    unit_number: str | None = None
    floor: str | None = None
    bedrooms: int | None = Field(default=None, ge=0)
    bathrooms: Decimal | None = Field(default=None, ge=0)
    area_sqft: Decimal | None = Field(default=None, ge=0)


class ListingSourceCreate(DomainModel):
    source_type: Literal["manual", "property_portal", "user_import", "partner_feed"]
    platform: str | None = None
    name: str = Field(min_length=1)

    @model_validator(mode="after")
    def require_portal_platform(self) -> "ListingSourceCreate":
        if self.source_type == "property_portal" and self.platform is None:
            raise ValueError("a property portal source requires a platform")
        return self


class ListingCreate(DomainModel):
    source_id: UUID
    unit_id: UUID | None = None
    external_listing_id: str | None = None
    source_url: str | None = None
    listing_type: Literal["whole_unit", "room"] = "whole_unit"
    listed_at: datetime | None = None

    @model_validator(mode="after")
    def normalize_timestamp(self) -> "ListingCreate":
        if self.listed_at is not None:
            self.listed_at = utc_datetime(self.listed_at)
        return self


class ProvenanceEvidence(DomainModel):
    raw_inline_payload: dict[str, Any] | list[Any] | str | None = None
    raw_storage_bucket: str | None = None
    raw_storage_path: str | None = None
    raw_content_sha256: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    raw_content_type: str | None = None
    raw_byte_size: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_evidence(self) -> "ProvenanceEvidence":
        has_inline = self.raw_inline_payload is not None
        has_bucket = self.raw_storage_bucket is not None
        has_path = self.raw_storage_path is not None
        if has_bucket != has_path:
            raise ValueError("storage bucket and path must be supplied together")
        if has_inline and has_path:
            raise ValueError("raw evidence cannot be both inline and remote")
        if (has_inline or has_path) and self.raw_content_sha256 is None:
            raise ValueError("raw evidence requires a SHA-256 hash")
        if has_path and (self.raw_content_type is None or self.raw_byte_size is None):
            raise ValueError("stored evidence requires content type and byte size")
        if has_inline and (
            self.raw_byte_size is None or self.raw_byte_size > MAX_INLINE_PAYLOAD_BYTES
        ):
            raise ValueError("inline evidence requires a size no greater than 256 KiB")
        return self


class ObservationCreate(ProvenanceEvidence):
    observed_at: datetime
    asking_rent: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    available_from: date | None = None
    availability_text: str | None = None
    max_occupants: int | None = Field(default=None, ge=1, le=99)
    landlord_resident: bool | None = Field(default=None, strict=True)
    two_occupants_allowed: bool | None = Field(default=None, strict=True)
    two_occupant_rent_sgd: Decimal | None = Field(default=None, gt=0)
    utilities_included: bool | None = Field(default=None, strict=True)
    cooking_allowed: bool | None = Field(default=None, strict=True)
    private_bathroom: bool | None = Field(default=None, strict=True)
    status: ListingStatus | None = None
    bedrooms: int | None = Field(default=None, ge=0)
    bathrooms: Decimal | None = Field(default=None, ge=0)
    area_sqft: Decimal | None = Field(default=None, ge=0)
    floor: str | None = None
    unit_number: str | None = None
    furnishing: str | None = None
    lease_term: str | None = None
    listing_url: str | None = None
    title: str | None = None
    description: str | None = None
    normalization_rule_set_version: str | None = None
    source_provenance: Literal["approved", "user_provided"] | None = None
    normalization_metadata: dict[str, Any] | None = None

    @model_validator(mode="after")
    def normalize_observed_at(self) -> "ObservationCreate":
        self.observed_at = utc_datetime(self.observed_at)
        return self

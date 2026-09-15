from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from api.acquisition.domain import JobParameters, SourceSnapshot


class SourceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    adapter_key: Literal["shichengzufang", "rentinsingapore", "hozuko"]
    allowed_domain: Literal[
        "www.shichengzufang.com", "rentinsingapore.com.sg", "www.hozuko.com"
    ]
    configuration: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True

    @model_validator(mode="after")
    def registered_pair(self) -> "SourceCreate":
        expected = {
            "shichengzufang": "www.shichengzufang.com",
            "rentinsingapore": "rentinsingapore.com.sg",
            "hozuko": "www.hozuko.com",
        }[self.adapter_key]
        if self.allowed_domain != expected:
            raise ValueError("adapter and domain must match the registered source")
        return self


class Authorized99coImport(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=1, max_length=5_000_000)
    authorization_reference: str = Field(
        min_length=3,
        max_length=500,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._:/#-]*$",
    )
    acknowledge_authorized: Literal[True]


class JobCreate(BaseModel):
    source_id: str
    snapshot: SourceSnapshot
    parameters: JobParameters


class JobControl(BaseModel):
    action: Literal["pause", "resume", "cancel"]


class SourceScheduleUpdate(BaseModel):
    enabled: bool
    incremental_interval_minutes: int = Field(ge=15, le=1440)
    reconciliation_interval_hours: int = Field(ge=6, le=168)


class RejectCommand(BaseModel):
    revision_id: str | None = None
    reason: str = Field(min_length=1, max_length=1000)


class ApproveCommand(BaseModel):
    revision_id: str | None = None


class BulkApproveCommand(BaseModel):
    item_ids: list[str] = Field(min_length=1, max_length=500)


class BulkRejectCommand(BaseModel):
    items: list[RejectCommand]
    item_ids: list[str]

    def pairs(self) -> list[tuple[str, RejectCommand]]:
        if (
            not self.items
            or len(self.item_ids) != len(self.items)
            or len(self.items) > 100
        ):
            raise ValueError("bulk review must contain 1-100 aligned items")
        return list(zip(self.item_ids, self.items, strict=True))


class BulkPublishCommand(BaseModel):
    listing_ids: list[str] = Field(min_length=1, max_length=100)


class CoreListingUpdate(BaseModel):
    property_name: str | None = Field(default=None, max_length=300)
    address: str | None = Field(default=None, max_length=1000)
    postal_code: str | None = Field(default=None, max_length=20)
    unit_number: str | None = Field(default=None, max_length=80)
    floor: str | None = Field(default=None, max_length=80)
    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=20000)
    asking_rent: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    available_from: date | None = None
    availability_text: str | None = Field(default=None, max_length=120)
    max_occupants: int | None = Field(default=None, ge=1, le=99)
    property_type: (
        Literal["condominium", "apartment", "hdb_block", "landed", "other"] | None
    ) = None
    bedrooms: int | None = Field(default=None, ge=0, le=99)
    bathrooms: Decimal | None = Field(default=None, ge=0, le=99)
    area_sqft: Decimal | None = Field(default=None, ge=0)
    furnishing: str | None = Field(default=None, max_length=120)
    lease_term: str | None = Field(default=None, max_length=240)
    listing_type: Literal["whole_unit", "room"] | None = None
    status: Literal["active", "unavailable"] | None = None
    publication_status: Literal["draft", "published", "archived"] | None = None
    reason: str = Field(min_length=3, max_length=1000)


class CoreListingDelete(BaseModel):
    confirmation: str
    reason: str = Field(min_length=3, max_length=1000)

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ShortlistModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ShortlistAddRequest(ShortlistModel):
    listing_id: UUID


class ShortlistListing(ShortlistModel):
    title: str | None = None
    monthly_rent_sgd: float | None = None
    bedrooms: int | None = None
    source_name: str | None = None
    source_url: str | None = None


class ShortlistItem(ShortlistModel):
    listing_id: UUID
    saved: bool
    is_active: bool | None
    saved_at: datetime | None = None
    saved_status: Literal["saved"] = "saved"
    listing_status: Literal["active", "inactive", "missing"] = "missing"
    listing: ShortlistListing | None = None


class ShortlistList(ShortlistModel):
    items: tuple[ShortlistItem, ...]

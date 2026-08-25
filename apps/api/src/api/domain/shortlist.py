from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ShortlistModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ShortlistAddRequest(ShortlistModel):
    listing_id: UUID


class ShortlistItem(ShortlistModel):
    listing_id: UUID
    saved: bool
    is_active: bool | None


class ShortlistList(ShortlistModel):
    items: tuple[ShortlistItem, ...]

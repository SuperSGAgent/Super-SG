"""One parameter authority shared by model tools and workflow authorization."""
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CommuteSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offset: int = Field(default=0, ge=0, le=100000)
    limit: int = Field(default=4, ge=1, le=4)
    listing_ids: tuple[UUID, ...] = Field(default=(), max_length=4,
        description="Exact observed candidate IDs intended for comparison/display. Empty instead uses ranked-pool offset pagination.")

    @model_validator(mode="after")
    def unambiguous_selection(self):
        if len(set(self.listing_ids)) != len(self.listing_ids):
            raise ValueError("ROUTE.DUPLICATE_SELECTED_IDS")
        if self.listing_ids and (self.offset or len(self.listing_ids) > self.limit):
            raise ValueError("ROUTE.SELECTION_CANNOT_COMBINE_OFFSET_OR_EXCEED_LIMIT")
        return self

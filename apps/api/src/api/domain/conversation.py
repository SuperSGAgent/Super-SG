from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from api.domain.normalization import FieldStatus, NormalizeListingResult

CONVERSATION_FIELDS = (
    "property_address", "unit_text", "monthly_rent_sgd", "bedrooms", "bathrooms",
    "floor_area_sqft", "furnished_status", "availability_date", "listing_url",
    "availability_text", "max_occupants", "property_type", "title", "description",
    "landlord_resident", "two_occupants_allowed", "two_occupant_rent_sgd",
    "utilities_included", "cooking_allowed", "private_bathroom",
    "source", "external_listing_id",
)
NORMALIZATION_FIELDS = tuple(field for field in CONVERSATION_FIELDS if field not in {"source", "external_listing_id"})


class ConversationModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExtractionEnvelope(ConversationModel):
    updates: dict[str, Any] = Field(default_factory=dict)
    ambiguous_fields: dict[str, str] = Field(default_factory=dict)
    invalid_fields: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_field_names(self) -> "ExtractionEnvelope":
        allowed = set(CONVERSATION_FIELDS)
        for name in (*self.updates, *self.ambiguous_fields, *self.invalid_fields):
            if name not in allowed:
                raise ValueError(f"unsupported extraction field: {name}")
        return self


class DraftListing(ConversationModel):
    conversation_id: UUID
    revision: int = Field(default=0, ge=0)
    values: dict[str, Any] = Field(default_factory=dict)
    statuses: dict[str, FieldStatus] = Field(default_factory=dict)
    field_sources: dict[str, int] = Field(default_factory=dict)
    integrity: str = ""

    @model_validator(mode="after")
    def validate_fields(self) -> "DraftListing":
        allowed = set(CONVERSATION_FIELDS)
        if any(name not in allowed for name in self.values):
            raise ValueError("draft contains unsupported fields")
        if any(name not in allowed for name in self.statuses):
            raise ValueError("draft contains unsupported statuses")
        if any(name not in allowed for name in self.field_sources):
            raise ValueError("draft contains unsupported sources")
        return self


class ConversationTurnRequest(ConversationModel):
    conversation_id: UUID
    turn_revision: int = Field(ge=1)
    message: str = Field(min_length=1, max_length=8000)
    draft: DraftListing | None = None
    confirm: bool = False


ConversationAction = Literal["FOLLOW_UP", "CONFIRMATION", "SAVED", "VALIDATION_ERROR"]


class ConversationTurnResponse(ConversationModel):
    action: ConversationAction
    draft: DraftListing
    question: str | None = None
    summary: dict[str, Any] = Field(default_factory=dict)
    result: NormalizeListingResult | None = None
    error_code: str | None = None


def empty_draft(conversation_id: UUID) -> DraftListing:
    return DraftListing(conversation_id=conversation_id)

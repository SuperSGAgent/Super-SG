from datetime import datetime
from uuid import UUID

from pydantic import Field, model_validator

from api.domain.preferences import PreferenceField, PreferenceModel, PreferenceValue

DURABLE_FIELDS = frozenset(
    {
        PreferenceField.RENTAL_PRIVACY,
        PreferenceField.COOKING_REQUIRED,
        PreferenceField.PRIVATE_BATHROOM_REQUIRED,
        PreferenceField.LANDLORD_RESIDENT_ACCEPTED,
        PreferenceField.FURNISHING,
        PreferenceField.PROPERTY_TYPE,
        PreferenceField.POLICY_PETS,
        PreferenceField.POLICY_VISITORS,
    }
)


class RememberRequest(PreferenceModel):
    task_id: UUID
    expected_preference_revision: int = Field(ge=0)
    expected_revision: int = Field(ge=0)
    fields: tuple[PreferenceField, ...] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def durable_only(self):
        if (
            len(set(self.fields)) != len(self.fields)
            or not set(self.fields) <= DURABLE_FIELDS
        ):
            raise ValueError("Select unique supported durable fields only")
        return self


class ForgetRequest(PreferenceModel):
    expected_revision: int = Field(ge=0)
    fields: tuple[PreferenceField, ...] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def durable_only(self):
        if (
            len(set(self.fields)) != len(self.fields)
            or not set(self.fields) <= DURABLE_FIELDS
        ):
            raise ValueError("Select unique supported durable fields only")
        return self


class MemoryEntry(PreferenceModel):
    preference: PreferenceValue
    source_task_id: UUID
    saved_at: datetime


class MemoryView(PreferenceModel):
    revision: int = 0
    entries: tuple[MemoryEntry, ...] = ()
    eligible: tuple[PreferenceValue, ...] = ()
    source_preference_revision: int | None = None

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from api.domain.preferences import PreferenceModel


class ListingFeedbackRequest(PreferenceModel):
    client_request_id: UUID
    listing_id: UUID
    source_snapshot_id: UUID | None = None
    expected_preference_revision: int = Field(ge=0)
    expected_feedback_revision: int = Field(ge=0)
    action: Literal["reject", "restore", "explain", "like", "unlike"]
    reason: str | None = Field(default=None, max_length=280)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value):
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def shape(self):
        if self.action in {"reject", "like"} and self.source_snapshot_id is None:
            raise ValueError("Feedback needs a specific source recommendation")
        if self.action not in {"reject", "like"} and self.source_snapshot_id is not None:
            raise ValueError("Existing feedback controls do not accept a new source")
        if self.action == "explain" and self.reason is None:
            raise ValueError("Explanation needs a reason")
        return self


class RejectedCandidate(PreferenceModel):
    listing_id: UUID
    source_title: str
    reason: str | None
    updated_at: datetime


class TaskFeedbackView(PreferenceModel):
    task_id: UUID
    preference_revision: int
    feedback_revision: int
    rejected: tuple[RejectedCandidate, ...] = ()
    liked: tuple[RejectedCandidate, ...] = ()
    replayed: bool = False
    applied_revision: int | None = None

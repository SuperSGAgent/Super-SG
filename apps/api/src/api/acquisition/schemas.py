from typing import Any, Literal

from pydantic import BaseModel, Field

from api.acquisition.domain import JobParameters, SourceSnapshot


class SourceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    adapter_key: Literal["shichengzufang"]
    allowed_domain: Literal["www.shichengzufang.com"]
    configuration: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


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
    item_ids: list[str] = Field(min_length=1, max_length=100)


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

"""Stable media identities and bounded, ephemeral read grants (SPEC-035)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

OWNER_MEDIA_TYPES = {
    "image/jpeg": "image",
    "image/png": "image",
    "image/webp": "image",
    "image/heic": "image",
    "video/mp4": "video",
    "video/webm": "video",
    "video/quicktime": "video",
}
CANONICAL_MIME_TYPES = sorted([*OWNER_MEDIA_TYPES, "image/avif"])
STAGING_MIME_TYPES = [
    "text/html",
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/avif",
]


class MediaError(RuntimeError):
    def __init__(self, code: str, status_code: int = 503):
        super().__init__(code)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class StoredObject:
    bucket: str
    path: str
    sha256: str
    byte_size: int
    content_type: str


class MediaModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MediaReference(MediaModel):
    kind: Literal["core", "staged"] = "core"
    id: UUID


class MediaReadRequest(MediaModel):
    references: list[MediaReference] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_references(self):
        if len({(item.kind, item.id) for item in self.references}) != len(
            self.references
        ):
            raise ValueError("duplicate media references")
        return self


class MediaReadGrant(MediaReference):
    url: str | None = None
    expires_at: datetime | None = None
    availability: Literal["available", "unavailable"] = "unavailable"


class MediaReadResult(MediaModel):
    items: list[MediaReadGrant]


MediaAnalysisStatus = Literal["completed", "skipped_too_large", "unavailable", "failed"]
MediaAnalysisErrorCode = Literal[
    "not_configured",
    "model_unavailable",
    "authentication_failed",
    "rate_limited",
    "timeout",
    "provider_unavailable",
    "invalid_response",
]


class MediaAnalysisResult(MediaModel):
    analysis: str | None = Field(default=None, max_length=4000)
    analysis_status: MediaAnalysisStatus
    analysis_error_code: MediaAnalysisErrorCode | None = None


class MediaUploadResult(MediaAnalysisResult):
    id: UUID
    media_type: Literal["image", "video"]
    url: None = None  # Compatibility field; a read grant is requested separately.

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class AcquisitionError(RuntimeError):
    """A fail-closed acquisition failure with a stable operator-facing code."""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    RETRYABLE = "retryable"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ReviewStatus(StrEnum):
    PENDING = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    IMPORT_FAILED = "import_failed"


class ExecutorMode(StrEnum):
    HTTP = "http"
    BROWSER = "browser"


class SourceSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    adapter_key: str = "shichengzufang"
    adapter_version: str
    parser_version: str
    allowed_domain: str = "www.shichengzufang.com"
    start_url: str
    executor_mode: ExecutorMode = ExecutorMode.HTTP

    @field_validator("start_url")
    @classmethod
    def start_url_is_bounded(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme != "https" or parsed.hostname != "www.shichengzufang.com":
            raise ValueError("start URL must use https on www.shichengzufang.com")
        if parsed.username or parsed.password or parsed.port:
            raise ValueError("start URL must not contain credentials or a custom port")
        return value


class JobParameters(BaseModel):
    model_config = ConfigDict(frozen=True)

    item_limit: int = Field(ge=1, le=500)
    page_limit: int = Field(ge=1, le=50)
    request_interval_ms: int = Field(ge=250, le=60_000)


class DiscoveryPage(BaseModel):
    listing_urls: tuple[str, ...]
    next_page_url: str | None = None


@dataclass(frozen=True)
class FetchResponse:
    url: str
    status_code: int
    content: bytes
    content_type: str
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")


@dataclass(frozen=True)
class StoredObject:
    bucket: str
    path: str
    sha256: str
    byte_size: int
    content_type: str


@dataclass(frozen=True)
class ClaimedJob:
    id: str
    source_id: str
    snapshot: SourceSnapshot
    parameters: JobParameters
    checkpoint: dict[str, Any]
    lease_owner: str
    lease_expires_at: datetime


class ContactData(BaseModel):
    name: str | None = None
    phone: str | None = None
    whatsapp: str | None = None
    wechat: str | None = None


class ImageReference(BaseModel):
    url: str
    position: int = Field(ge=0)


class ListingDetail(BaseModel):
    external_id: str
    source_url: str
    title: str
    address: str
    asking_rent: Decimal | None = None
    currency: str = "SGD"
    bedrooms: int | None = None
    bathrooms: Decimal | None = None
    area_sqft: Decimal | None = None
    room_type: str | None = None
    available_from: date | None = None
    description: str | None = None
    images: tuple[ImageReference, ...] = ()
    contact: ContactData = Field(default_factory=ContactData)
    evidence: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def required_identity(self) -> "ListingDetail":
        if not self.external_id.strip() or not self.title.strip() or not self.address.strip():
            raise ValueError("external_id, title, and address are required")
        return self


MATERIAL_FIELDS = frozenset(
    {
        "asking_rent",
        "currency",
        "available_from",
        "address",
        "room_type",
        "bedrooms",
        "bathrooms",
        "area_sqft",
        "description",
        "title",
    }
)


def material_diff(
    previous: dict[str, Any] | None, current: dict[str, Any]
) -> dict[str, Any]:
    if previous is None:
        return {
            key: {"before": None, "after": current.get(key)}
            for key in MATERIAL_FIELDS
            if current.get(key) is not None
        }
    return {
        key: {"before": previous.get(key), "after": current.get(key)}
        for key in MATERIAL_FIELDS
        if previous.get(key) != current.get(key)
    }

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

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


class JobMode(StrEnum):
    INCREMENTAL = "incremental"
    INVENTORY_RECONCILIATION = "inventory_reconciliation"


APPROVED_SOURCE_DOMAINS = {
    "shichengzufang": "www.shichengzufang.com",
    "rentinsingapore": "rentinsingapore.com.sg",
    "hozuko": "www.hozuko.com",
}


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
        if parsed.scheme != "https":
            raise ValueError("start URL must use https")
        if parsed.username or parsed.password or parsed.port:
            raise ValueError("start URL must not contain credentials or a custom port")
        return value

    @model_validator(mode="after")
    def source_origin_is_registered(self) -> "SourceSnapshot":
        domain = APPROVED_SOURCE_DOMAINS.get(self.adapter_key)
        if domain is None:
            raise ValueError("adapter key is not registered")
        if self.allowed_domain != domain or urlparse(self.start_url).hostname != domain:
            raise ValueError(
                "adapter domain and start URL must match the registered source"
            )
        return self


class JobParameters(BaseModel):
    model_config = ConfigDict(frozen=True)

    # None means crawl until the approved source is exhausted. Zero remains
    # invalid so immutable job parameters never contain an ambiguous limit.
    item_limit: int | None = Field(default=None, ge=1, le=500)
    page_limit: int | None = Field(default=None, ge=1, le=50)
    request_interval_ms: int = Field(ge=250, le=60_000)
    mode: JobMode = JobMode.INCREMENTAL
    published_from: datetime | None = None
    published_to: datetime | None = None
    overlap_hours: int = Field(default=24, ge=0, le=168)
    strict_publication_window: bool = True
    stability_passes: int = Field(default=2, ge=2, le=3)

    @field_validator("published_from", "published_to")
    @classmethod
    def normalize_window_time(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=ZoneInfo("Asia/Singapore"))
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def valid_publication_window(self) -> "JobParameters":
        if self.mode == JobMode.INVENTORY_RECONCILIATION:
            if self.published_from is not None or self.published_to is not None:
                raise ValueError(
                    "inventory reconciliation must scan the full inventory"
                )
            return self
        if (
            self.published_from is not None
            and self.published_to is not None
            and self.published_from >= self.published_to
        ):
            raise ValueError("published_from must be earlier than published_to")
        return self


class DiscoveryPage(BaseModel):
    listing_urls: tuple[str, ...]
    next_page_url: str | None = None
    pagination_anomaly: bool = False
    # Adapter-owned routing pages are not listing inventories. Their frozen
    # link/label evidence is retained in the job checkpoint, not source config.
    catalog_urls: tuple[str, ...] = ()
    catalog_evidence: dict[str, str] = Field(default_factory=dict)
    source_catalog_scope: bool = False
    catalog_label: str | None = None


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


class ListingSourceDetails(BaseModel):
    """Source-native facts preserved alongside canonical matching fields."""

    category: str | None = None
    mrt: str | None = None
    tags: tuple[str, ...] = ()
    feature_codes: tuple[str, ...] = ()
    tenant_requirement_codes: tuple[str, ...] = ()
    labeled_fields: dict[str, str] = Field(default_factory=dict)
    property_type: str | None = None
    availability_text: str | None = None
    max_occupants: int | None = Field(default=None, ge=1, le=99)
    furnishing: str | None = None
    fact_evidence: dict[str, dict[str, Any]] = Field(default_factory=dict)
    policy_evidence: dict[str, tuple[dict[str, Any], ...]] = Field(default_factory=dict)
    evidence_conflicts: tuple[dict[str, Any], ...] = ()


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
    property_type: str | None = None
    availability_text: str | None = None
    max_occupants: int | None = Field(default=None, ge=1, le=99)
    furnishing: str | None = None
    source_published_at: datetime | None = None
    source_updated_at: datetime | None = None
    description: str | None = None
    source_details: ListingSourceDetails = Field(default_factory=ListingSourceDetails)
    images: tuple[ImageReference, ...] = ()
    contact: ContactData = Field(default_factory=ContactData)
    evidence: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def required_identity(self) -> "ListingDetail":
        if (
            not self.external_id.strip()
            or not self.title.strip()
            or not self.address.strip()
        ):
            raise ValueError("external_id, title, and address are required")
        return self


MATERIAL_FIELDS = frozenset(
    {
        "asking_rent",
        "currency",
        "available_from",
        "property_type",
        "availability_text",
        "max_occupants",
        "furnishing",
        "address",
        "room_type",
        "bedrooms",
        "bathrooms",
        "area_sqft",
        "description",
        "title",
        "source_details",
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

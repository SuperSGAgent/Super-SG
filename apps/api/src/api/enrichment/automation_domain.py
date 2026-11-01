from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class EnrichmentEnqueueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_request_id: UUID


class EnrichmentEnqueueResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: UUID
    kind: Literal["geo", "poi"]
    status: Literal["queued", "running", "succeeded", "failed", "stale"]
    policy_version: Literal["public-enrichment-v1"] = "public-enrichment-v1"


class PublicEnrichmentHealth(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    search_configured: bool
    policy_version: Literal["public-enrichment-v1"] = "public-enrichment-v1"
    queue: dict[str, int]
    reserved_search_attempts: int = Field(ge=0)
    actual_search_attempts: int = Field(ge=0)
    search_successes: int = Field(ge=0)
    search_failures: int = Field(ge=0)
    cache_hits: int = Field(ge=0)
    dead_letters: int = Field(ge=0)
    mean_latency_ms: float | None
    p95_latency_ms: float | None
    budget_usage: dict
    limits: dict[str, int | None]
    circuit_open_until: str | None
    cost_status: Literal["calls_measured_provider_price_not_configured"] = (
        "calls_measured_provider_price_not_configured"
    )

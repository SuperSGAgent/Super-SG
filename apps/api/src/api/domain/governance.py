from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class ReleaseStatus(StrEnum):
    DRAFT = "draft"
    EVALUATED = "evaluated"
    STAGED = "staged"
    ACTIVE = "active"
    RETIRED = "retired"


class EvaluationMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_count: int = Field(ge=10, le=100_000)
    requirement_retention_rate: float = Field(ge=0, le=1)
    structured_success_rate: float = Field(ge=0, le=1)
    tool_success_rate: float = Field(ge=0, le=1)
    hard_violation_rate: float = Field(ge=0, le=1)
    unsupported_claim_rate: float = Field(ge=0, le=1)
    p95_latency_ms: int = Field(ge=0, le=600_000)
    estimated_cost_microusd: int = Field(ge=0)
    evaluation_budget_microusd: int = Field(gt=0)

class EvaluationGateResult(BaseModel):
    passed: bool
    threshold_version: str = "m09-gate-v1"
    failures: tuple[str, ...]


def evaluate_metrics(metrics: EvaluationMetrics) -> EvaluationGateResult:
    checks = (
        (metrics.requirement_retention_rate >= 0.98, "requirement_retention_below_0_98"),
        (metrics.structured_success_rate >= 0.98, "structured_success_below_0_98"),
        (metrics.tool_success_rate >= 0.95, "tool_success_below_0_95"),
        (metrics.hard_violation_rate == 0, "hard_condition_violation"),
        (metrics.unsupported_claim_rate == 0, "unsupported_claim"),
        (metrics.p95_latency_ms <= 15_000, "p95_latency_above_15000ms"),
        (
            metrics.estimated_cost_microusd <= metrics.evaluation_budget_microusd,
            "evaluation_cost_above_budget",
        ),
    )
    failures = tuple(code for passed, code in checks if not passed)
    return EvaluationGateResult(passed=not failures, failures=failures)


def validate_artifact_sha256(value: str) -> str:
    normalized = value.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", normalized):
        raise ValueError("artifact_sha256 must be a SHA-256 hex digest")
    return normalized


RUNTIME_CONTROL_KEYS = frozenset(
    {
        "llm.completion",
        "provider.openai",
        "provider.grok",
        "provider.openai_compatible",
        "provider.local",
    }
)

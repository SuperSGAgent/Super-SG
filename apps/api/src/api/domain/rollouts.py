from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import StrEnum


class RolloutPhase(StrEnum):
    SHADOW = "shadow"
    CANARY = "canary"
    PRODUCTION = "production"
    COMPLETED = "completed"
    ROLLED_BACK = "rolled_back"


@dataclass(frozen=True)
class RolloutGate:
    passed: bool
    failures: tuple[str, ...]
    metrics: dict[str, float | int | str | None]


def assignment_bucket(rollout_id: str, task_id: str) -> int:
    digest = hashlib.sha256(f"{rollout_id}:{task_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % 100


def evaluate_rollout_observations(
    observations: list[dict[str, object]],
    *,
    minimum_samples: int,
    require_execution_quality: bool = True,
) -> RolloutGate:
    sample_count = len(observations)
    successes = sum(item.get("success") is True for item in observations)
    structured = sum(item.get("structured_success") is True for item in observations)
    quality = ("tool_success", "hard_violation", "unsupported_claim")
    measured = {
        field: [item[field] for item in observations if type(item.get(field)) is bool]
        for field in quality
    }
    tools = sum(value is True for value in measured["tool_success"])
    hard = sum(value is True for value in measured["hard_violation"])
    unsupported = sum(value is True for value in measured["unsupported_claim"])
    latencies = sorted(int(item.get("latency_ms") or 0) for item in observations)
    p95_index = max(0, min(sample_count - 1, (95 * sample_count + 99) // 100 - 1))
    p95 = latencies[p95_index] if latencies else 0
    denominator = max(sample_count, 1)
    complete = sample_count > 0 and all(
        len(measured[field]) == sample_count for field in quality
    )
    metrics: dict[str, float | int | str | None] = {
        "measurement_scope": "execution_quality"
        if require_execution_quality
        else "shadow_generation_only",
        "sample_count": sample_count,
        "success_rate": successes / denominator,
        "structured_success_rate": structured / denominator,
        "tool_success_rate": tools / len(measured["tool_success"])
        if measured["tool_success"]
        else None,
        "hard_violation_count": hard if measured["hard_violation"] else None,
        "unsupported_claim_count": unsupported
        if measured["unsupported_claim"]
        else None,
        "p95_latency_ms": p95,
        **{f"{field}_measured_count": len(measured[field]) for field in quality},
        **{
            f"{field}_unmeasured_count": sample_count - len(measured[field])
            for field in quality
        },
    }
    checks = (
        (sample_count >= minimum_samples, "insufficient_samples"),
        (successes / denominator >= 0.98, "success_below_0_98"),
        (structured / denominator >= 0.98, "structured_success_below_0_98"),
        (
            not require_execution_quality or complete,
            "execution_quality_unmeasured",
        ),
        (
            not require_execution_quality
            or len(measured["tool_success"]) != sample_count
            or tools / denominator >= 0.95,
            "tool_success_below_0_95",
        ),
        (hard == 0, "hard_condition_violation"),
        (unsupported == 0, "unsupported_claim"),
        (p95 <= 15_000, "p95_latency_above_15000ms"),
    )
    failures = tuple(code for passed, code in checks if not passed)
    return RolloutGate(not failures, failures, metrics)


def next_phase(current: str) -> RolloutPhase:
    transitions = {
        RolloutPhase.SHADOW.value: RolloutPhase.CANARY,
        RolloutPhase.CANARY.value: RolloutPhase.PRODUCTION,
        RolloutPhase.PRODUCTION.value: RolloutPhase.COMPLETED,
    }
    if current not in transitions:
        raise ValueError("rollout cannot advance")
    return transitions[current]

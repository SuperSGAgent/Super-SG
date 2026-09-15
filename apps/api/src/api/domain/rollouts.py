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
    metrics: dict[str, float | int]


def assignment_bucket(rollout_id: str, task_id: str) -> int:
    digest = hashlib.sha256(f"{rollout_id}:{task_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % 100


def evaluate_rollout_observations(
    observations: list[dict[str, object]], *, minimum_samples: int
) -> RolloutGate:
    sample_count = len(observations)
    successes = sum(bool(item.get("success")) for item in observations)
    structured = sum(bool(item.get("structured_success")) for item in observations)
    tools = sum(bool(item.get("tool_success")) for item in observations)
    hard = sum(bool(item.get("hard_violation")) for item in observations)
    unsupported = sum(bool(item.get("unsupported_claim")) for item in observations)
    latencies = sorted(int(item.get("latency_ms") or 0) for item in observations)
    p95_index = max(0, min(sample_count - 1, (95 * sample_count + 99) // 100 - 1))
    p95 = latencies[p95_index] if latencies else 0
    denominator = max(sample_count, 1)
    metrics: dict[str, float | int] = {
        "sample_count": sample_count,
        "success_rate": successes / denominator,
        "structured_success_rate": structured / denominator,
        "tool_success_rate": tools / denominator,
        "hard_violation_count": hard,
        "unsupported_claim_count": unsupported,
        "p95_latency_ms": p95,
    }
    checks = (
        (sample_count >= minimum_samples, "insufficient_samples"),
        (successes / denominator >= 0.98, "success_below_0_98"),
        (structured / denominator >= 0.98, "structured_success_below_0_98"),
        (tools / denominator >= 0.95, "tool_success_below_0_95"),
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

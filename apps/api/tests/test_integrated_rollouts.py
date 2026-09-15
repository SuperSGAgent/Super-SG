from uuid import uuid4

from api.domain.rollouts import (
    RolloutPhase,
    assignment_bucket,
    evaluate_rollout_observations,
    next_phase,
)
from api.services.rollouts import record_observation


def passing_observations(count: int = 10) -> list[dict[str, object]]:
    return [
        {
            "success": True,
            "structured_success": True,
            "tool_success": True,
            "hard_violation": False,
            "unsupported_claim": False,
            "latency_ms": 500 + index,
        }
        for index in range(count)
    ]


def test_assignment_is_stable_and_bounded() -> None:
    first = assignment_bucket("rollout", "task")
    assert first == assignment_bucket("rollout", "task")
    assert 0 <= first < 100
    assert first != assignment_bucket("rollout", "other-task")


def test_rollout_gate_requires_samples_and_zero_safety_violations() -> None:
    assert evaluate_rollout_observations(
        passing_observations(), minimum_samples=10
    ).passed
    too_small = evaluate_rollout_observations(
        passing_observations(9), minimum_samples=10
    )
    assert too_small.failures == ("insufficient_samples",)
    unsafe = passing_observations()
    unsafe[0]["hard_violation"] = True
    unsafe[1]["unsupported_claim"] = True
    result = evaluate_rollout_observations(unsafe, minimum_samples=10)
    assert "hard_condition_violation" in result.failures
    assert "unsupported_claim" in result.failures


def test_rollout_progression_cannot_skip_phases() -> None:
    assert next_phase("shadow") == RolloutPhase.CANARY
    assert next_phase("canary") == RolloutPhase.PRODUCTION
    assert next_phase("production") == RolloutPhase.COMPLETED


def test_failed_rollout_observation_fails_structured_and_tool_outcomes_closed() -> None:
    class CaptureSession:
        item = None

        def add(self, item):
            self.item = item

    session = CaptureSession()
    observation = record_observation(
        session,
        rollout_id=uuid4(),
        workflow_run_id=uuid4(),
        task_id=uuid4(),
        release_id=uuid4(),
        mode="canary",
        model="fixture",
        success=False,
        latency_ms=100,
        input_tokens=None,
        output_tokens=None,
        total_tokens=None,
        error_code="LLM.TIMEOUT",
    )
    assert session.item is observation
    assert observation.structured_success is False
    assert observation.tool_success is False

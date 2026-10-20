from types import SimpleNamespace
from uuid import uuid4

from api.domain.rollouts import (
    RolloutPhase,
    assignment_bucket,
    evaluate_rollout_observations,
    next_phase,
)
from api.services.rollouts import record_observation, rollout_gate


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


def test_failed_generation_does_not_invent_tool_execution_outcomes() -> None:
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
    assert observation.tool_success is None
    assert observation.hard_violation is None
    assert observation.unsupported_claim is None
    assert observation.quality_evidence == {}


def test_unmeasured_quality_is_not_a_passing_zero_violation_measurement():
    samples = passing_observations()
    for item in samples:
        for field in ("tool_success", "hard_violation", "unsupported_claim"):
            item.pop(field)
    gate = evaluate_rollout_observations(samples, minimum_samples=10)
    assert not gate.passed
    assert gate.failures == ("execution_quality_unmeasured",)
    assert gate.metrics["tool_success_rate"] is None
    assert gate.metrics["hard_violation_count"] is None
    assert gate.metrics["unsupported_claim_count"] is None
    assert gate.metrics["tool_success_unmeasured_count"] == 10


def test_partial_safety_measurement_cannot_hide_unknown_remainder():
    samples = passing_observations()
    samples[0]["hard_violation"] = None
    gate = evaluate_rollout_observations(samples, minimum_samples=10)
    assert not gate.passed
    assert "execution_quality_unmeasured" in gate.failures
    assert gate.metrics["hard_violation_measured_count"] == 9
    assert gate.metrics["hard_violation_unmeasured_count"] == 1


def test_truthy_strings_or_numbers_are_not_quality_measurements():
    samples = passing_observations()
    samples[0].update(tool_success="true", hard_violation=0, unsupported_claim="false")
    gate = evaluate_rollout_observations(samples, minimum_samples=10)
    assert not gate.passed
    assert gate.metrics["tool_success_unmeasured_count"] == 1
    assert gate.metrics["hard_violation_unmeasured_count"] == 1
    assert gate.metrics["unsupported_claim_unmeasured_count"] == 1


def test_shadow_does_not_claim_or_require_unexecuted_target_tools():
    samples = passing_observations()
    for sample in samples:
        sample.update(tool_success=None, hard_violation=None, unsupported_claim=None)
    gate = evaluate_rollout_observations(
        samples, minimum_samples=10, require_execution_quality=False
    )
    assert gate.passed
    assert gate.metrics["measurement_scope"] == "shadow_generation_only"
    assert gate.metrics["tool_success_rate"] is None
    # The exact same evidence is insufficient to advance production.
    assert not evaluate_rollout_observations(samples, minimum_samples=10).passed
    samples[0]["hard_violation"] = True
    assert (
        "hard_condition_violation"
        in evaluate_rollout_observations(
            samples, minimum_samples=10, require_execution_quality=False
        ).failures
    )


def test_explicitly_measured_tool_failures_still_block():
    samples = passing_observations()
    samples[0]["tool_success"] = False
    gate = evaluate_rollout_observations(samples, minimum_samples=10)
    assert not gate.passed
    assert "tool_success_below_0_95" in gate.failures


def test_successful_generation_keeps_tool_safety_and_grounding_unknown():
    session = SimpleNamespace(add=lambda _: None)
    observation = record_observation(
        session,
        rollout_id=uuid4(),
        workflow_run_id=uuid4(),
        task_id=uuid4(),
        release_id=uuid4(),
        mode="canary",
        model="fixture-not-a-live-provider",
        success=True,
        latency_ms=100,
        input_tokens=10,
        output_tokens=10,
        total_tokens=20,
    )
    assert observation.structured_success is True
    assert observation.tool_success is None
    assert observation.hard_violation is None
    assert observation.unsupported_claim is None


def test_service_uses_phase_scope_without_replacing_unknowns_by_success():
    samples = [
        SimpleNamespace(
            success=True,
            structured_success=True,
            tool_success=None,
            hard_violation=None,
            unsupported_claim=None,
            latency_ms=200,
        )
        for _ in range(10)
    ]
    session = SimpleNamespace(scalars=lambda _: SimpleNamespace(all=lambda: samples))
    from datetime import UTC, datetime

    rollout = SimpleNamespace(
        id=uuid4(),
        phase="shadow",
        phase_started_at=datetime.now(UTC),
        minimum_samples=10,
        metrics={},
    )
    assert rollout_gate(session, rollout)["gate_passed"] is True
    assert rollout.metrics["tool_success_rate"] is None
    rollout.phase = "canary"
    assert rollout_gate(session, rollout)["gate_passed"] is False
    assert "execution_quality_unmeasured" in rollout.metrics["failures"]

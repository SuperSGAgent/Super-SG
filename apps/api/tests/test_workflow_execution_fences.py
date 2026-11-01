"""Independent crash/deadline probes, isolated PostgreSQL and no provider calls."""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session
from test_bounded_workflows import _start, _task
from test_bounded_workflows import postgres_engine as existing_postgres_engine

from api.domain.workflows import (
    ToolRunStatus,
    WorkflowConflictError,
    WorkflowPhase,
)
from api.services.workflows import RentalWorkflowService


@pytest.fixture(scope="module")
def postgres_engine():
    yield from existing_postgres_engine.__wrapped__()


def queued(session):
    task = _task(session)
    run = _start(session, task.id)
    service = RentalWorkflowService(session)
    service.transition(run, WorkflowPhase.VALIDATING, reason="fault-probe")
    service.transition(run, WorkflowPhase.QUERYING, reason="fault-probe")
    tool = service.authorize_tool(run, tool_name="preferences.snapshot",
        proposal_id="fault-probe", parameters={}, permissions={"listing:search"},
        expected_preference_revision=0)
    return task, run, tool, service


def expired():
    return datetime.now(UTC) - timedelta(seconds=1)


def test_expired_run_reclaims_stop_at_original_attempt_limit(postgres_engine):
    with Session(postgres_engine) as session:
        task = _task(session)
        run = _start(session, task.id)
        for _ in range(2):
            run.lease_expires_at = expired()
            assert _start(session, task.id).id == run.id
        run.lease_expires_at = expired()
        with pytest.raises(WorkflowConflictError):
            _start(session, task.id)
        assert run.attempt_count == 3


def test_reclaim_preserves_persisted_time_budget(postgres_engine):
    with Session(postgres_engine) as session:
        task = _task(session)
        run = _start(session, task.id)
        run.time_budget_ms = 1000
        run.lease_expires_at = expired()
        before = datetime.now(UTC)
        _start(session, task.id)
        assert 0 < (run.deadline_at - before).total_seconds() < 1.1


def test_crashed_async_reclaim_does_not_exceed_max_attempts(postgres_engine):
    with Session(postgres_engine) as session:
        _, _, tool, service = queued(session)
        tool.max_attempts = 1
        assert service.claim_async_tool(worker_id="worker-a", lease_seconds=30).id == tool.id
        tool.lease_expires_at = expired()
        assert service.claim_async_tool(worker_id="worker-b", lease_seconds=30) is None
        assert tool.attempt_count == 1 and tool.status == "failed"
        assert tool.error_code == "WORKFLOW.TOOL_ATTEMPTS_EXHAUSTED"


@pytest.mark.parametrize("terminal", [False, True])
def test_async_claim_does_not_dispatch_expired_or_completed_parent(postgres_engine, terminal):
    with Session(postgres_engine) as session:
        _, run, tool, service = queued(session)
        if terminal:
            # A terminal response need not wait for an optional queued read.
            run.status = "completed"
        else:
            run.deadline_at = expired()
        assert service.claim_async_tool(worker_id="worker", lease_seconds=30) is None
        assert tool.status == "failed" and tool.attempt_count == 0


@pytest.mark.parametrize("cause,code", [
    ("parent", "WORKFLOW.TIME_BUDGET_EXPIRED"),
    ("lease", "WORKFLOW.TOOL_LEASE_EXPIRED"),
    ("tool", "WORKFLOW.TOOL_EXECUTION_TIMEOUT"),
    ("terminal", "WORKFLOW.PARENT_TERMINATED"),
])
def test_late_async_completion_never_promotes_a_current_result(postgres_engine, cause, code):
    with Session(postgres_engine) as session:
        _, run, tool, service = queued(session)
        service.claim_async_tool(worker_id="worker", lease_seconds=30)
        if cause == "parent":
            run.deadline_at = expired()
        elif cause == "lease":
            tool.lease_expires_at = expired()
        elif cause == "terminal":
            run.status = "completed"
        else:
            tool.started_at = datetime.now(UTC) - timedelta(hours=1)
        assert service.complete_async_tool(tool_run_id=tool.id, worker_id="worker",
            result={"late_fact": True}) == ToolRunStatus.FAILED
        assert tool.result == {} and tool.error_code == code
        assert not tool.retryable and tool.lease_owner is None


def test_reclaimed_async_attempt_rejects_previous_owner_and_resets_timeout(postgres_engine):
    with Session(postgres_engine) as session:
        _, _, tool, service = queued(session)
        service.claim_async_tool(worker_id="old", lease_seconds=30)
        tool.started_at = datetime.now(UTC) - timedelta(hours=1)
        tool.lease_expires_at = expired()
        service.claim_async_tool(worker_id="new", lease_seconds=30)
        with pytest.raises(WorkflowConflictError):
            service.complete_async_tool(tool_run_id=tool.id, worker_id="old", result={"old": True})
        assert service.complete_async_tool(tool_run_id=tool.id, worker_id="new",
            result={"current": True}) == ToolRunStatus.SUCCEEDED
        assert tool.result == {"current": True} and tool.attempt_count == 2


@pytest.mark.parametrize("finish", ["success", "failure"])
def test_cancelled_async_work_is_not_promoted_or_retried(postgres_engine, finish):
    with Session(postgres_engine) as session:
        _, run, tool, service = queued(session)
        service.claim_async_tool(worker_id="worker", lease_seconds=30)
        service.cancel_tool(tool.id, actor="fixture")
        run.deadline_at = expired()
        if finish == "success":
            status = service.complete_async_tool(tool_run_id=tool.id, worker_id="worker", result={"late": True})
        else:
            status = service.fail_async_tool(tool_run_id=tool.id, worker_id="worker",
                code="TEMPORARY", detail="fixture", retryable=True)
        assert status == ToolRunStatus.CANCELLED and tool.result == {}
        assert tool.lease_owner is None


def test_async_failure_after_parent_deadline_cannot_schedule_retry(postgres_engine):
    with Session(postgres_engine) as session:
        _, run, tool, service = queued(session)
        service.claim_async_tool(worker_id="worker", lease_seconds=30)
        run.deadline_at = expired()
        assert service.fail_async_tool(tool_run_id=tool.id, worker_id="worker",
            code="TEMPORARY", detail="fixture", retryable=True) == ToolRunStatus.FAILED
        assert not tool.retryable and tool.error_code == "WORKFLOW.TIME_BUDGET_EXPIRED"


@pytest.mark.parametrize("terminal", ["failed", "cancelled"])
def test_parent_termination_and_locked_child_complete_without_deadlock(postgres_engine, terminal):
    """Parent holds run, worker holds child: neither may wait on the other."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from sqlalchemy import select, text

    from api.persistence.models import RentalWorkflowToolRun

    with Session(postgres_engine) as seed, seed.begin():
        _, run, tool, service = queued(seed)
        claimed = service.claim_async_tool(worker_id="worker", lease_seconds=30)
        assert claimed.id == tool.id
        run_id, tool_id = run.id, tool.id
    child_locked, complete_allowed = Event(), Event()

    def complete():
        with Session(postgres_engine) as worker, worker.begin():
            owned = worker.scalar(select(RentalWorkflowToolRun).where(
                RentalWorkflowToolRun.id == tool_id).with_for_update())
            assert owned.status == "running" and owned.lease_owner == "worker"
            child_locked.set()
            assert complete_allowed.wait(5)
            return RentalWorkflowService(worker).complete_async_tool(
                tool_run_id=tool_id, worker_id="worker", result={"late": True})

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(complete)
        assert child_locked.wait(5)
        try:
            with Session(postgres_engine) as parent, parent.begin():
                parent.execute(text("SET LOCAL lock_timeout = '1500ms'"))
                service = RentalWorkflowService(parent)
                run = service.run_by_id(run_id, lock=True)
                complete_allowed.set()
                if terminal == "failed":
                    service.fail_run(run, code="FIXTURE.FAILURE", retryable=False)
                else:
                    service.transition(run, WorkflowPhase.CANCELLED, reason="fixture")
                parent.flush()  # Must not update a worker-locked child.
        finally:
            complete_allowed.set()
        expected = ToolRunStatus.CANCELLED if terminal == "cancelled" else ToolRunStatus.FAILED
        assert future.result(timeout=5) == expected
    with Session(postgres_engine) as session:
        stored = session.get(RentalWorkflowToolRun, tool_id)
        assert stored.status == expected.value and stored.result == {}
        assert stored.lease_owner is None

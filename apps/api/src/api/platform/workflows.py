"""Shared lease/idempotency/budget/event machinery.

ORM models, revision authority, tool registry and concurrent-read exception are
injected by each domain. Legacy SQL fields named preference_revision are storage
compatibility only; this module never reads preference payloads or rental rules.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from api.platform.workflow_contracts import (
    ToolRunStatus,
    WorkflowBudgetError,
    WorkflowConflictError,
    WorkflowInProgressError,
    WorkflowNotFoundError,
    WorkflowPhase,
    WorkflowStatus,
    require_transition,
)


@dataclass(frozen=True)
class WorkflowModels:
    run: Any
    tool: Any
    event: Any
    task: Any


@dataclass(frozen=True)
class StartedWorkflow:
    run: Any
    reclaimed: bool


def tool_idempotency_key(
    *, run_id: UUID, tool_name: str, proposal_id: str, parameters: dict[str, Any]
) -> str:
    payload = json.dumps(
        {
            "run_id": str(run_id),
            "tool_name": tool_name,
            "proposal_id": proposal_id,
            "parameters": parameters,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


class DurableWorkflowService:
    def __init__(self, session: Session, *, models: WorkflowModels, validate_tool,
                 exclusive_filter, current_revision):
        self.session = session
        self.models = models
        self.validate_tool = validate_tool
        self.exclusive_filter = exclusive_filter
        self.current_revision = current_revision

    def start(
        self,
        *,
        user_id: str,
        task_id: UUID,
        client_message_id: str,
        request_hash: str,
        expected_preference_revision: int,
        release_id: UUID | None,
        max_tool_calls: int,
        time_budget_ms: int,
        lease_owner: str,
        lease_seconds: int,
        max_run_attempts: int = 3,
        exclusive_task_turn: bool = False,
    ) -> StartedWorkflow:
        now = datetime.now(UTC)
        task = self.session.scalar(
            select(self.models.task)
            .where(self.models.task.id == task_id, self.models.task.user_id == user_id)
            .with_for_update()
        )
        if task is None:
            raise WorkflowNotFoundError
        if exclusive_task_turn:
            # Serialize dialogue turns even when a factual no-op does not bump
            # preference revision. The owned task row is already locked above.
            other = self.session.scalar(select(self.models.run).where(
                self.models.run.task_id == task_id,
                self.models.run.client_message_id != client_message_id,
                self.models.run.status == WorkflowStatus.RUNNING.value,
                self.models.run.lease_expires_at > now,
                # Only a server-owned read-only route batch may overlap chat.
                # Names/lease-owner prefixes are not authority to bypass the
                # conversation fence. Route results retain their own revision
                # checks and become stale when a chat edits the requirements.
                self.exclusive_filter(self.models.run, user_id),
            ).limit(1))
            if other is not None:
                raise WorkflowInProgressError(str(other.id))
        run = self.session.scalar(
            select(self.models.run)
            .where(
                self.models.run.task_id == task_id,
                self.models.run.client_message_id == client_message_id,
            )
            .with_for_update()
        )
        if run is not None:
            if run.request_hash != request_hash:
                raise WorkflowConflictError("client message id was reused")
            if run.status == WorkflowStatus.COMPLETED.value:
                return StartedWorkflow(run=run, reclaimed=False)
            has_live_lease = bool(
                run.status == WorkflowStatus.RUNNING.value
                and run.lease_expires_at
                and run.lease_expires_at > now
            )
            if has_live_lease:
                raise WorkflowInProgressError(str(run.id))
            retryable_failure = (
                run.status == WorkflowStatus.FAILED.value
                and run.last_error_retryable
                and run.attempt_count < max_run_attempts
            )
            expired_run = (
                run.status == WorkflowStatus.RUNNING.value
                and run.attempt_count < max_run_attempts
            )
            if not (retryable_failure or expired_run):
                raise WorkflowConflictError(f"run is {run.status}")
            run.status = WorkflowStatus.RUNNING.value
            run.phase = WorkflowPhase.UNDERSTANDING.value
            run.attempt_count += 1
            run.deadline_at = now + timedelta(milliseconds=run.time_budget_ms)
            run.lease_owner = lease_owner
            run.lease_expires_at = now + timedelta(seconds=lease_seconds)
            run.last_error_code = None
            run.last_error_retryable = False
            run.completed_at = None
            self.append_event(
                run,
                "run.reclaimed",
                {"attempt": run.attempt_count, "reason": "expired_or_retryable"},
            )
            self.session.flush()
            return StartedWorkflow(run=run, reclaimed=True)

        run = self.models.run(
            task_id=task_id,
            client_message_id=client_message_id,
            request_hash=request_hash,
            expected_preference_revision=expected_preference_revision,
            status=WorkflowStatus.RUNNING.value,
            phase=WorkflowPhase.UNDERSTANDING.value,
            max_tool_calls=max(1, min(max_tool_calls, 16)),
            time_budget_ms=max(1_000, min(time_budget_ms, 120_000)),
            deadline_at=now
            + timedelta(milliseconds=max(1_000, min(time_budget_ms, 120_000))),
            lease_owner=lease_owner,
            lease_expires_at=now + timedelta(seconds=lease_seconds),
            release_id=release_id,
        )
        self.session.add(run)
        self.session.flush()
        self.append_event(
            run,
            "run.started",
            {
                "preference_revision": expected_preference_revision,
                "time_budget_ms": run.time_budget_ms,
                "max_tool_calls": run.max_tool_calls,
            },
        )
        self.session.flush()
        return StartedWorkflow(run=run, reclaimed=False)

    def owned_run(
        self, *, user_id: str, run_id: UUID, lock: bool = False
    ) -> Any:
        statement = (
            select(self.models.run)
            .join(self.models.task, self.models.task.id == self.models.run.task_id)
            .where(self.models.run.id == run_id, self.models.task.user_id == user_id)
        )
        if lock:
            statement = statement.with_for_update()
        run = self.session.scalar(statement)
        if run is None:
            raise WorkflowNotFoundError
        return run

    def run_by_id(self, run_id: UUID, *, lock: bool = False) -> Any:
        statement = select(self.models.run).where(self.models.run.id == run_id)
        if lock:
            statement = statement.with_for_update()
        run = self.session.scalar(statement)
        if run is None:
            raise WorkflowNotFoundError
        return run

    def events_after(
        self, *, user_id: str, run_id: UUID, after: int, limit: int = 200
    ) -> list[Any]:
        self.owned_run(user_id=user_id, run_id=run_id)
        return list(
            self.session.scalars(
                select(self.models.event)
                .where(
                    self.models.event.run_id == run_id,
                    self.models.event.sequence > max(after, 0),
                )
                .order_by(self.models.event.sequence)
                .limit(min(max(limit, 1), 500))
            ).all()
        )

    def append_event(
        self,
        run: Any,
        event_type: str,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        event = self.models.event(
            run_id=run.id,
            sequence=run.next_event_sequence,
            event_type=event_type,
            phase=run.phase,
            payload=payload or {},
        )
        run.next_event_sequence += 1
        self.session.add(event)
        return event

    def transition(
        self,
        run: Any,
        target: WorkflowPhase,
        *,
        reason: str,
    ) -> None:
        current = WorkflowPhase(run.phase)
        require_transition(current, target)
        run.phase = target.value
        if target == WorkflowPhase.COMPLETED:
            run.status = WorkflowStatus.COMPLETED.value
            run.completed_at = datetime.now(UTC)
            run.lease_owner = None
            run.lease_expires_at = None
        elif target == WorkflowPhase.FAILED:
            run.status = WorkflowStatus.FAILED.value
            run.completed_at = datetime.now(UTC)
            run.lease_owner = None
            run.lease_expires_at = None
        elif target == WorkflowPhase.CANCELLED:
            run.status = WorkflowStatus.CANCELLED.value
            run.completed_at = datetime.now(UTC)
            run.lease_owner = None
            run.lease_expires_at = None
        if target in {WorkflowPhase.FAILED, WorkflowPhase.CANCELLED}:
            # A dead parent cannot authorize a still-running/queued child.
            # Late workers retain normal status/revision rejection, not a lease.
            children = self.session.scalars(select(self.models.tool).where(
                self.models.tool.run_id == run.id,
                self.models.tool.status.in_((ToolRunStatus.RUNNING.value,
                    ToolRunStatus.QUEUED.value, ToolRunStatus.RETRYABLE.value)))
                .with_for_update(skip_locked=True))
            # Workers lock child then parent. Never wait for their child while
            # holding this parent; their completion/claim checks terminal state.
            for child in children:
                status = ToolRunStatus.FAILED if target == WorkflowPhase.FAILED else ToolRunStatus.CANCELLED
                self._finish_tool(child, status)
                child.error_code = "WORKFLOW.PARENT_TERMINATED"
                child.retryable = False
                self.append_event(run, "tool.terminated", {
                    "tool_run_id": str(child.id), "tool": child.tool_name,
                    "code": child.error_code, "reason": reason})
        self.append_event(
            run, "phase.changed", {"phase": target.value, "reason": reason}
        )

    def record_model_result(
        self,
        run: Any,
        *,
        model: str,
        fallback_used: bool,
        usage: dict[str, int | None],
    ) -> None:
        self._ensure_budget(run)
        self.append_event(
            run,
            "model.completed",
            {"model": model, "fallback_used": fallback_used, "usage": usage},
        )

    def authorize_tool(
        self,
        run: Any,
        *,
        tool_name: str,
        proposal_id: str,
        parameters: dict[str, Any],
        permissions: set[str],
        expected_preference_revision: int,
    ) -> Any:
        self._ensure_budget(run)
        definition, parsed = self.validate_tool(
            name=tool_name,
            phase=WorkflowPhase(run.phase),
            permissions=permissions,
            parameters=parameters,
        )
        normalized = parsed.model_dump(mode="json")
        key = tool_idempotency_key(
            run_id=run.id,
            tool_name=tool_name,
            proposal_id=proposal_id,
            parameters=normalized,
        )
        existing = self.session.scalar(
            select(self.models.tool).where(
                self.models.tool.run_id == run.id,
                self.models.tool.idempotency_key == key,
            )
        )
        if existing is not None:
            return existing
        if run.tool_calls_used >= run.max_tool_calls:
            raise WorkflowBudgetError("tool call limit reached")
        status = (
            ToolRunStatus.RUNNING
            if definition.execution_mode == "sync"
            else ToolRunStatus.QUEUED
        )
        tool_run = self.models.tool(
            run_id=run.id,
            task_id=run.task_id,
            idempotency_key=key,
            tool_name=definition.name,
            tool_version=definition.version,
            required_permission=definition.required_permission,
            execution_mode=definition.execution_mode,
            status=status.value,
            phase=run.phase,
            parameters=normalized,
            expected_preference_revision=expected_preference_revision,
            timeout_ms=definition.timeout_ms,
            max_attempts=definition.max_attempts,
            attempt_count=1 if definition.execution_mode == "sync" else 0,
            started_at=datetime.now(UTC)
            if definition.execution_mode == "sync"
            else None,
        )
        run.tool_calls_used += 1
        self.session.add(tool_run)
        self.session.flush()
        self.append_event(
            run,
            "tool.authorized",
            {
                "tool_run_id": str(tool_run.id),
                "tool": definition.name,
                "version": definition.version,
                "execution_mode": definition.execution_mode,
            },
        )
        return tool_run

    def fail_sync_tool(self, run, tool_run, *, code: str) -> None:
        if tool_run.status != ToolRunStatus.RUNNING.value or tool_run.run_id != run.id:
            raise WorkflowConflictError("sync tool is not running in this workflow")
        self._finish_tool(tool_run, ToolRunStatus.FAILED)
        tool_run.error_code = code[:160]
        tool_run.retryable = False
        self.append_event(run, "tool.failed", {"tool_run_id": str(tool_run.id),
                                             "tool": tool_run.tool_name, "code": code[:160]})

    def succeed_sync_tool(
        self,
        run: Any,
        tool_run: Any,
        *,
        result: dict[str, Any],
        result_preference_revision: int,
    ) -> None:
        self._ensure_budget(run)
        if tool_run.status == ToolRunStatus.SUCCEEDED.value:
            return
        if tool_run.status != ToolRunStatus.RUNNING.value:
            raise WorkflowConflictError(f"tool run is {tool_run.status}")
        if (
            tool_run.started_at
            and (datetime.now(UTC) - tool_run.started_at).total_seconds() * 1000
            > tool_run.timeout_ms
        ):
            raise WorkflowBudgetError(f"tool {tool_run.tool_name} timed out")
        tool_run.status = ToolRunStatus.SUCCEEDED.value
        tool_run.result = result
        tool_run.result_preference_revision = result_preference_revision
        tool_run.completed_at = datetime.now(UTC)
        self.append_event(
            run,
            "tool.succeeded",
            {
                "tool_run_id": str(tool_run.id),
                "tool": tool_run.tool_name,
                "preference_revision": result_preference_revision,
            },
        )

    def complete_run(
        self,
        run: Any,
        *,
        response_payload: dict[str, Any],
        resulting_preference_revision: int,
    ) -> None:
        run.resulting_preference_revision = resulting_preference_revision
        run.response_payload = response_payload
        self.transition(run, WorkflowPhase.COMPLETED, reason="response_committed")

    def fail_run(self, run: Any, *, code: str, retryable: bool) -> None:
        if run.status != WorkflowStatus.RUNNING.value:
            return
        run.last_error_code = code[:160]
        run.last_error_retryable = retryable
        self.transition(run, WorkflowPhase.FAILED, reason=code[:160])

    def claim_async_tool(
        self,
        *,
        worker_id: str,
        lease_seconds: int,
        tool_names: set[str] | None = None,
    ) -> Any:
        now = datetime.now(UTC)
        statement = select(self.models.tool).where(
            self.models.tool.execution_mode == "async",
            self.models.tool.status.in_(
                [
                    ToolRunStatus.QUEUED.value,
                    ToolRunStatus.RETRYABLE.value,
                    ToolRunStatus.RUNNING.value,
                ]
            ),
            self.models.tool.available_at <= now,
            or_(
                self.models.tool.lease_expires_at.is_(None),
                self.models.tool.lease_expires_at < now,
            ),
        )
        if tool_names is not None:
            statement = statement.where(self.models.tool.tool_name.in_(tool_names))
        for _ in range(16):  # Bound stale-queue cleanup per worker poll.
            tool_run = self.session.scalar(
                statement.order_by(
                    self.models.tool.available_at, self.models.tool.created_at
                )
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if tool_run is None:
                return None
            run = self.run_by_id(tool_run.run_id, lock=True)
            now = datetime.now(UTC)
            if tool_run.cancel_requested_at is not None:
                self._finish_tool(tool_run, ToolRunStatus.CANCELLED)
                self.append_event(run, "tool.cancelled", {
                    "tool_run_id": str(tool_run.id), "tool": tool_run.tool_name})
            else:
                code = self._async_admission_error(run, now)
                if code is None and tool_run.attempt_count >= tool_run.max_attempts:
                    code = "WORKFLOW.TOOL_ATTEMPTS_EXHAUSTED"
                if code is None:
                    break
                self._reject_async_tool(run, tool_run, code=code)
            # Remove inadmissible work from the queue, then inspect the next row.
            self.session.flush()
        else:
            return None
        tool_run.status = ToolRunStatus.RUNNING.value
        tool_run.lease_owner = worker_id
        tool_run.lease_expires_at = now + timedelta(seconds=lease_seconds)
        tool_run.started_at = now  # Timeout belongs to this bounded attempt.
        tool_run.attempt_count += 1
        self.append_event(
            run,
            "tool.started",
            {
                "tool_run_id": str(tool_run.id),
                "tool": tool_run.tool_name,
                "attempt": tool_run.attempt_count,
            },
        )
        self.session.flush()
        return tool_run

    @staticmethod
    def _async_admission_error(run: Any, now: datetime) -> str | None:
        if run.status != WorkflowStatus.RUNNING.value:
            return "WORKFLOW.PARENT_TERMINATED"
        if run.deadline_at <= now:
            return "WORKFLOW.TIME_BUDGET_EXPIRED"
        return None

    def _reject_async_tool(self, run: Any, tool_run: Any, *, code: str) -> None:
        # Provider-specific observations may already be durable elsewhere. Do
        # not promote this out-of-budget completion to a current tool result.
        status = (ToolRunStatus.CANCELLED if run.status == WorkflowStatus.CANCELLED.value
                  else ToolRunStatus.FAILED)
        self._finish_tool(tool_run, status)
        tool_run.result = {}
        tool_run.error_code = code
        tool_run.retryable = False
        self.append_event(run, "tool.cancelled" if status == ToolRunStatus.CANCELLED else "tool.failed", {
            "tool_run_id": str(tool_run.id), "tool": tool_run.tool_name,
            "code": code, "result_discarded": True})

    def complete_async_tool(
        self,
        *,
        tool_run_id: UUID,
        worker_id: str,
        result: dict[str, Any],
    ) -> ToolRunStatus:
        tool_run = self._locked_tool(tool_run_id)
        if (
            tool_run.status != ToolRunStatus.RUNNING.value
            or tool_run.lease_owner != worker_id
        ):
            raise WorkflowConflictError("tool lease is not owned by worker")
        run = self.run_by_id(tool_run.run_id, lock=True)
        task = self.session.scalar(
            select(self.models.task).where(self.models.task.id == tool_run.task_id).with_for_update()
        )
        if task is None:
            raise WorkflowNotFoundError
        if tool_run.cancel_requested_at is not None:
            self._finish_tool(tool_run, ToolRunStatus.CANCELLED)
            self.append_event(
                run,
                "tool.cancelled",
                {"tool_run_id": str(tool_run.id), "tool": tool_run.tool_name},
            )
            return ToolRunStatus.CANCELLED
        now = datetime.now(UTC)
        code = self._async_admission_error(run, now)
        if code is None and (tool_run.lease_expires_at is None or tool_run.lease_expires_at <= now):
            code = "WORKFLOW.TOOL_LEASE_EXPIRED"
        if code is None and (tool_run.started_at is None or
                (now - tool_run.started_at).total_seconds() * 1000 > tool_run.timeout_ms):
            code = "WORKFLOW.TOOL_EXECUTION_TIMEOUT"
        if code is not None:
            self._reject_async_tool(run, tool_run, code=code)
            return ToolRunStatus(tool_run.status)
        if self.current_revision(task) != tool_run.expected_preference_revision:
            self._finish_tool(tool_run, ToolRunStatus.STALE)
            tool_run.result_preference_revision = self.current_revision(task)
            self.append_event(
                run,
                "tool.stale",
                {
                    "tool_run_id": str(tool_run.id),
                    "tool": tool_run.tool_name,
                    "expected_revision": tool_run.expected_preference_revision,
                    "current_revision": self.current_revision(task),
                },
            )
            return ToolRunStatus.STALE
        self._finish_tool(tool_run, ToolRunStatus.SUCCEEDED)
        tool_run.result = result
        tool_run.result_preference_revision = self.current_revision(task)
        self.append_event(
            run,
            "tool.succeeded",
            {
                "tool_run_id": str(tool_run.id),
                "tool": tool_run.tool_name,
                "preference_revision": self.current_revision(task),
            },
        )
        return ToolRunStatus.SUCCEEDED

    def fail_async_tool(
        self,
        *,
        tool_run_id: UUID,
        worker_id: str,
        code: str,
        detail: str,
        retryable: bool,
    ) -> ToolRunStatus:
        tool_run = self._locked_tool(tool_run_id)
        if (
            tool_run.status != ToolRunStatus.RUNNING.value
            or tool_run.lease_owner != worker_id
        ):
            raise WorkflowConflictError("tool lease is not owned by worker")
        run = self.run_by_id(tool_run.run_id, lock=True)
        if tool_run.cancel_requested_at is not None:
            self._finish_tool(tool_run, ToolRunStatus.CANCELLED)
            self.append_event(run, "tool.cancelled", {
                "tool_run_id": str(tool_run.id), "tool": tool_run.tool_name})
            return ToolRunStatus.CANCELLED
        admission_error = self._async_admission_error(run, datetime.now(UTC))
        if admission_error is not None:
            self._reject_async_tool(run, tool_run, code=admission_error)
            return ToolRunStatus(tool_run.status)
        can_retry = retryable and tool_run.attempt_count < tool_run.max_attempts
        status = ToolRunStatus.RETRYABLE if can_retry else ToolRunStatus.FAILED
        tool_run.status = status.value
        tool_run.retryable = can_retry
        tool_run.error_code = code[:160]
        tool_run.error_detail = detail[:1000]
        tool_run.lease_owner = None
        tool_run.lease_expires_at = None
        if can_retry:
            tool_run.available_at = datetime.now(UTC) + timedelta(
                seconds=min(2**tool_run.attempt_count, 30)
            )
        else:
            tool_run.completed_at = datetime.now(UTC)
        self.append_event(
            run,
            "tool.retry_scheduled" if can_retry else "tool.failed",
            {
                "tool_run_id": str(tool_run.id),
                "tool": tool_run.tool_name,
                "attempt": tool_run.attempt_count,
                "error_code": tool_run.error_code,
            },
        )
        return status

    def cancel_tool(self, tool_run_id: UUID, *, actor: str) -> Any:
        tool_run = self._locked_tool(tool_run_id)
        if tool_run.status not in {
            ToolRunStatus.QUEUED.value,
            ToolRunStatus.RETRYABLE.value,
            ToolRunStatus.RUNNING.value,
        }:
            raise WorkflowConflictError(f"tool run is {tool_run.status}")
        run = self.run_by_id(tool_run.run_id, lock=True)
        tool_run.cancel_requested_at = datetime.now(UTC)
        if tool_run.status != ToolRunStatus.RUNNING.value:
            self._finish_tool(tool_run, ToolRunStatus.CANCELLED)
        self.append_event(
            run,
            "tool.cancel_requested",
            {
                "tool_run_id": str(tool_run.id),
                "tool": tool_run.tool_name,
                "actor": actor,
            },
        )
        return tool_run

    def _locked_tool(self, tool_run_id: UUID) -> Any:
        tool_run = self.session.scalar(
            select(self.models.tool)
            .where(self.models.tool.id == tool_run_id)
            .with_for_update()
        )
        if tool_run is None:
            raise WorkflowNotFoundError
        return tool_run

    def _ensure_budget(self, run: Any) -> None:
        if run.status != WorkflowStatus.RUNNING.value:
            raise WorkflowConflictError(f"run is {run.status}")
        if datetime.now(UTC) > run.deadline_at:
            raise WorkflowBudgetError("time budget expired")

    @staticmethod
    def _finish_tool(tool_run: Any, status: ToolRunStatus) -> None:
        tool_run.status = status.value
        tool_run.lease_owner = None
        tool_run.lease_expires_at = None
        tool_run.completed_at = datetime.now(UTC)

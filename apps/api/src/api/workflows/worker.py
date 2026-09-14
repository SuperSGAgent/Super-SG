from __future__ import annotations

from sqlalchemy import select

from api.config import settings
from api.persistence.models import UserTask
from api.persistence.session import SessionFactory
from api.services.workflows import RentalWorkflowService


def run_once() -> bool:
    with SessionFactory.begin() as session:
        tool_run = RentalWorkflowService(session).claim_async_tool(
            worker_id=settings.WORKFLOW_WORKER_ID,
            lease_seconds=settings.WORKFLOW_LEASE_SECONDS,
        )
    if tool_run is None:
        return False

    try:
        if tool_run.tool_name != "preferences.snapshot":
            raise ValueError("WORKFLOW.UNKNOWN_EXECUTOR")
        with SessionFactory() as session:
            task = session.scalar(select(UserTask).where(UserTask.id == tool_run.task_id))
            if task is None:
                raise ValueError("WORKFLOW.TASK_NOT_FOUND")
            result = {
                "preference_revision": task.preference_revision,
                "preference_state": dict(task.preference_state or {}),
            }
        with SessionFactory.begin() as session:
            RentalWorkflowService(session).complete_async_tool(
                tool_run_id=tool_run.id,
                worker_id=settings.WORKFLOW_WORKER_ID,
                result=result,
            )
    except Exception as exc:  # noqa: BLE001
        code = str(exc)
        retryable = code not in {
            "WORKFLOW.UNKNOWN_EXECUTOR",
            "WORKFLOW.TASK_NOT_FOUND",
        }
        with SessionFactory.begin() as session:
            RentalWorkflowService(session).fail_async_tool(
                tool_run_id=tool_run.id,
                worker_id=settings.WORKFLOW_WORKER_ID,
                code=code if code.startswith("WORKFLOW.") else "WORKFLOW.TOOL_FAILED",
                detail=type(exc).__name__,
                retryable=retryable,
            )
    return True

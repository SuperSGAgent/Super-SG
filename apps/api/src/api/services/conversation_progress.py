"""Read-only, exact-request, owner-scoped durable progress for every module."""
from datetime import UTC, datetime

from sqlalchemy import select

from api.domain.conversation_progress import ConversationProgress
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowRun
from api.services.user_tasks import UserTaskNotFoundError, UserTaskService


def conversation_progress(session, *, user_id, task_id, client_message_id):
    task = UserTaskService(session)._owned_task(user_id, task_id)
    now = datetime.now(UTC)
    if task.status != "active" or (task.retention_expires_at and task.retention_expires_at <= now):
        raise UserTaskNotFoundError
    run = session.scalar(select(RentalWorkflowRun).where(
        RentalWorkflowRun.task_id == task_id,
        RentalWorkflowRun.client_message_id == client_message_id))
    if run is None:
        return ConversationProgress(stage="starting")
    if run.status == "completed":
        return ConversationProgress(stage="ready")
    if run.status != "running" or run.deadline_at <= now:
        return ConversationProgress(stage="failed")
    event = session.scalar(select(RentalWorkflowEvent).where(
        RentalWorkflowEvent.run_id == run.id,
        RentalWorkflowEvent.event_type.in_(("agent.phase", "tool.authorized", "tool.succeeded", "tool.failed")))
        .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
    if event is None:
        stage = "understanding"
    elif event.event_type in {"tool.succeeded", "tool.failed"}:
        stage = "validating"
    elif event.event_type == "agent.phase" and event.payload.get("stage") == "model":
        stage = "validating" if run.tool_calls_used else "understanding"
    else:
        tool = event.payload.get("tool", "")
        stage = ("checking_travel" if tool.startswith(("commute.", "journey.")) else
                 "retrieving" if tool.startswith(("listings.", "market.", "products.", "secondhand.")) else "understanding")
    return ConversationProgress(stage=stage)

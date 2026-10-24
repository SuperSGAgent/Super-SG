"""Rental adapter for the shared durable workflow authority.

SQL names stay stable so existing history, workers and audit readers remain valid.
"""
from sqlalchemy import exists

from api.domain.workflows import validate_tool_proposal
from api.persistence.models import (
    AdvisorRouteBatch,
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
    UserTask,
)
from api.platform.workflows import (
    DurableWorkflowService,
    StartedWorkflow,
    WorkflowModels,
    tool_idempotency_key,
)


def _exclusive_filter(run_model, user_id):
    return ~exists().where(
        AdvisorRouteBatch.workflow_run_id == run_model.id,
        AdvisorRouteBatch.user_id == user_id,
        AdvisorRouteBatch.task_id == run_model.task_id,
    )


class RentalWorkflowService(DurableWorkflowService):
    def __init__(self, session):
        super().__init__(session,
            models=WorkflowModels(RentalWorkflowRun, RentalWorkflowToolRun,
                                  RentalWorkflowEvent, UserTask),
            validate_tool=validate_tool_proposal,
            exclusive_filter=_exclusive_filter,
            current_revision=lambda task: task.preference_revision)


__all__ = ['RentalWorkflowService', 'StartedWorkflow', 'tool_idempotency_key']

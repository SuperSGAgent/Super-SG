from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel


class WorkflowPhase(StrEnum):
    UNDERSTANDING = "understanding"
    VALIDATING = "validating"
    QUERYING = "querying"
    CLARIFYING = "clarifying"
    ENRICHING = "enriching"
    COMPARING = "comparing"
    RESPONDING = "responding"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorkflowStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ToolRunStatus(StrEnum):
    PROPOSED = "proposed"
    QUEUED = "queued"
    RUNNING = "running"
    RETRYABLE = "retryable"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    STALE = "stale"


TERMINAL_PHASES = {
    WorkflowPhase.COMPLETED,
    WorkflowPhase.FAILED,
    WorkflowPhase.CANCELLED,
}

ALLOWED_TRANSITIONS: dict[WorkflowPhase, frozenset[WorkflowPhase]] = {
    WorkflowPhase.UNDERSTANDING: frozenset(
        {WorkflowPhase.VALIDATING, WorkflowPhase.FAILED, WorkflowPhase.CANCELLED}
    ),
    WorkflowPhase.VALIDATING: frozenset(
        {
            WorkflowPhase.QUERYING,
            WorkflowPhase.CLARIFYING,
            WorkflowPhase.RESPONDING,
            WorkflowPhase.FAILED,
            WorkflowPhase.CANCELLED,
        }
    ),
    WorkflowPhase.QUERYING: frozenset(
        {
            WorkflowPhase.CLARIFYING,
            WorkflowPhase.ENRICHING,
            WorkflowPhase.COMPARING,
            WorkflowPhase.RESPONDING,
            WorkflowPhase.FAILED,
            WorkflowPhase.CANCELLED,
        }
    ),
    WorkflowPhase.CLARIFYING: frozenset(
        {WorkflowPhase.RESPONDING, WorkflowPhase.FAILED, WorkflowPhase.CANCELLED}
    ),
    WorkflowPhase.ENRICHING: frozenset(
        {
            WorkflowPhase.COMPARING,
            WorkflowPhase.RESPONDING,
            WorkflowPhase.FAILED,
            WorkflowPhase.CANCELLED,
        }
    ),
    WorkflowPhase.COMPARING: frozenset(
        {WorkflowPhase.RESPONDING, WorkflowPhase.FAILED, WorkflowPhase.CANCELLED}
    ),
    WorkflowPhase.RESPONDING: frozenset(
        {WorkflowPhase.COMPLETED, WorkflowPhase.FAILED, WorkflowPhase.CANCELLED}
    ),
    WorkflowPhase.COMPLETED: frozenset(),
    WorkflowPhase.FAILED: frozenset(),
    WorkflowPhase.CANCELLED: frozenset(),
}


class WorkflowError(RuntimeError):
    code = "WORKFLOW.ERROR"


class WorkflowNotFoundError(WorkflowError):
    code = "WORKFLOW.NOT_FOUND"


class WorkflowConflictError(WorkflowError):
    code = "WORKFLOW.CONFLICT"


class WorkflowInProgressError(WorkflowConflictError):
    code = "WORKFLOW.IN_PROGRESS"


class WorkflowTransitionError(WorkflowConflictError):
    code = "WORKFLOW.INVALID_TRANSITION"


class WorkflowBudgetError(WorkflowConflictError):
    code = "WORKFLOW.BUDGET_EXHAUSTED"


class UnknownToolError(WorkflowError):
    code = "WORKFLOW.UNKNOWN_TOOL"


class ToolPermissionError(WorkflowError):
    code = "WORKFLOW.TOOL_FORBIDDEN"


class ToolParameterError(WorkflowError):
    code = "WORKFLOW.TOOL_PARAMETERS_INVALID"


class StaleToolResultError(WorkflowConflictError):
    code = "WORKFLOW.STALE_RESULT"


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    version: str
    allowed_phases: frozenset[WorkflowPhase]
    required_permission: str
    execution_mode: Literal["sync", "async"]
    parameters_model: type[BaseModel]
    timeout_ms: int
    max_attempts: int


def require_transition(current: WorkflowPhase, target: WorkflowPhase) -> None:
    if target not in ALLOWED_TRANSITIONS[current]:
        raise WorkflowTransitionError(f"{current.value} -> {target.value}")



class ToolRegistry:
    """A bounded module-owned registry; no global implicit business tools."""

    def __init__(self, definitions):
        self.definitions = dict(definitions)

    def validate(self, *, name, phase, permissions, parameters):
        definition = self.definitions.get(name)
        if definition is None:
            raise UnknownToolError(name)
        if phase not in definition.allowed_phases:
            raise WorkflowTransitionError(f"tool {name} is not allowed during {phase.value}")
        if definition.required_permission not in permissions:
            raise ToolPermissionError(definition.required_permission)
        try:
            return definition, definition.parameters_model.model_validate(parameters)
        except ValueError as exc:
            raise ToolParameterError(name) from exc

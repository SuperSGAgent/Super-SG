from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

TaskType = Literal["find_home", "list_property", "journey", "secondhand"]
TaskStatus = Literal["active", "completed", "archived"]


class UserTaskModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UserTaskCreate(UserTaskModel):
    task_type: TaskType
    title: str = Field(min_length=1, max_length=160)
    state: dict[str, Any] = Field(default_factory=dict)


class UserTaskUpdate(UserTaskModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    status: TaskStatus | None = None
    state: dict[str, Any]
    expected_revision: int = Field(ge=1)


class TaskConversationMessage(UserTaskModel):
    id: str
    sequence: int = Field(ge=1)
    role: Literal["user", "assistant"]
    content: str


class UserTaskItem(UserTaskModel):
    feedback_revision: int = Field(default=0, ge=0)
    id: UUID
    task_type: TaskType
    status: TaskStatus
    title: str
    state: dict[str, Any]
    revision: int
    created_at: datetime
    updated_at: datetime
    last_activity_at: datetime
    agent_release_id: UUID | None = None
    agent_release_assigned_at: datetime | None = None
    capability_state: dict[str, Any] = Field(default_factory=dict)
    capability_revision: int = Field(default=0, ge=0)
    preference_state: dict[str, Any] = Field(default_factory=dict)
    preference_revision: int = Field(default=0, ge=0)
    conversation_turn_sequence: int = Field(default=0, ge=0)
    conversation_messages: tuple[TaskConversationMessage, ...] = ()
    preference_constraints: tuple[dict[str, Any], ...] = ()
    is_guest: bool = False
    retention_expires_at: datetime | None = None


class UserTaskList(UserTaskModel):
    items: tuple[UserTaskItem, ...]

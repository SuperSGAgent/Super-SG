from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

TaskType = Literal["find_home", "list_property"]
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


class UserTaskItem(UserTaskModel):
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


class UserTaskList(UserTaskModel):
    items: tuple[UserTaskItem, ...]

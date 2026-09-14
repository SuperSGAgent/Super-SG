from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domain.user_tasks import (
    TaskStatus,
    TaskType,
    UserTaskCreate,
    UserTaskItem,
    UserTaskList,
    UserTaskUpdate,
)
from api.persistence.models import AgentRelease, UserTask


class UserTaskNotFoundError(LookupError):
    pass


class UserTaskRevisionConflictError(RuntimeError):
    pass


class UserTaskService:
    def __init__(self, session: Session):
        self.session = session

    def create(self, user_id: str, request: UserTaskCreate) -> UserTaskItem:
        release = self.session.scalar(
            select(AgentRelease).where(
                AgentRelease.status == "published", AgentRelease.is_default.is_(True)
            )
        )
        task = UserTask(
            user_id=user_id,
            task_type=request.task_type,
            status="active",
            title=request.title,
            state=request.state,
            agent_release_id=release.id if release else None,
            agent_release_assigned_at=datetime.now(UTC) if release else None,
        )
        self.session.add(task)
        self.session.flush()
        self.session.refresh(task)
        return _to_item(task)

    def get(self, user_id: str, task_id: UUID) -> UserTaskItem:
        task = self._owned_task(user_id, task_id)
        return _to_item(task)

    def list_for_user(
        self,
        user_id: str,
        *,
        task_type: TaskType | None = None,
        status: TaskStatus | None = None,
    ) -> UserTaskList:
        statement = select(UserTask).where(UserTask.user_id == user_id)
        if task_type is not None:
            statement = statement.where(UserTask.task_type == task_type)
        if status is not None:
            statement = statement.where(UserTask.status == status)
        statement = statement.order_by(
            UserTask.last_activity_at.desc(), UserTask.id.desc()
        )
        return UserTaskList(
            items=tuple(_to_item(task) for task in self.session.scalars(statement))
        )

    def update(
        self, user_id: str, task_id: UUID, request: UserTaskUpdate
    ) -> UserTaskItem:
        task = self._owned_task(user_id, task_id, lock=True)
        if task.revision != request.expected_revision:
            raise UserTaskRevisionConflictError
        if request.title is not None:
            task.title = request.title
        if request.status is not None:
            task.status = request.status
        task.state = request.state
        task.revision += 1
        self.session.flush()
        self.session.refresh(task)
        return _to_item(task)

    def _owned_task(
        self, user_id: str, task_id: UUID, *, lock: bool = False
    ) -> UserTask:
        statement = select(UserTask).where(
            UserTask.id == task_id, UserTask.user_id == user_id
        )
        if lock:
            statement = statement.with_for_update()
        task = self.session.scalar(statement)
        if task is None:
            raise UserTaskNotFoundError
        return task


def _to_item(task: UserTask) -> UserTaskItem:
    return UserTaskItem(
        id=task.id,
        task_type=task.task_type,
        status=task.status,
        title=task.title,
        state=dict(task.state or {}),
        revision=task.revision,
        created_at=task.created_at,
        updated_at=task.updated_at,
        last_activity_at=task.last_activity_at,
        agent_release_id=task.agent_release_id,
        agent_release_assigned_at=task.agent_release_assigned_at,
    )

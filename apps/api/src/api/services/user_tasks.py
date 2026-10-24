from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domain.preferences import PreferenceState, empty_preference_state
from api.domain.user_tasks import (
    TaskConversationMessage,
    TaskStatus,
    TaskType,
    UserTaskCreate,
    UserTaskItem,
    UserTaskList,
    UserTaskUpdate,
)
from api.persistence.models import (
    AgentRelease,
    CapabilityTaskState,
    CapabilityTurn,
    RentalPreferenceTurn,
    UserTask,
)
from api.services.media import scrub_media_state
from api.services.rental_preferences import migrate_legacy_state, project_constraints
from api.services.renter_memory import RenterMemoryService


class UserTaskNotFoundError(LookupError):
    pass


class UserTaskRevisionConflictError(RuntimeError):
    pass


class UserTaskService:
    def __init__(self, session: Session):
        self.session = session

    def create(
        self, user_id: str, request: UserTaskCreate, *, is_guest: bool = False
    ) -> UserTaskItem:
        release = self.session.scalar(
            select(AgentRelease).where(
                AgentRelease.status == "published", AgentRelease.is_default.is_(True)
            )
        )
        initial_preferences = (
            RenterMemoryService(self.session).seed(user_id)
            if request.task_type == "find_home" and not is_guest
            else empty_preference_state()
        )
        task = UserTask(
            user_id=user_id,
            task_type=request.task_type,
            status="active",
            title=request.title,
            state=scrub_media_state(request.state),
            agent_release_id=release.id if release else None,
            agent_release_assigned_at=datetime.now(UTC) if release else None,
            preference_state=(
                initial_preferences.model_dump(mode="json")
                if request.task_type == "find_home"
                else {}
            ),
            preference_revision=initial_preferences.revision,
            is_guest=is_guest,
            retention_expires_at=(
                datetime.now(UTC) + timedelta(days=30) if is_guest else None
            ),
        )
        self.session.add(task)
        self.session.flush()
        self.session.refresh(task)
        return self._to_item(task)

    def get(self, user_id: str, task_id: UUID) -> UserTaskItem:
        task = self._owned_task(user_id, task_id)
        return self._to_item(task)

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
            items=tuple(self._to_item(task) for task in self.session.scalars(statement))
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
        task.state = scrub_media_state(request.state)
        task.revision += 1
        self.session.flush()
        self.session.refresh(task)
        return self._to_item(task)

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

    @staticmethod
    def _current_ui_state(task: UserTask, preferences: PreferenceState):
        state = scrub_media_state(task.state or {})
        if preferences.consultation.listing_feedback.revision > 0 and state.get("searchSession") is not None:
            # UI state is client-writable. Even a forged matching version must
            # not revive rejected cards: restore only through current snapshots.
            state = {**state, "searchSession": None}
        return state

    def _to_item(self, task: UserTask) -> UserTaskItem:
        if task.task_type not in {"find_home", "list_property"}:
            return self._to_capability_item(task)
        turns = self.session.scalars(
            select(RentalPreferenceTurn)
            .where(RentalPreferenceTurn.task_id == task.id)
            .order_by(RentalPreferenceTurn.sequence.desc())
            .limit(50)
        ).all()
        messages: list[TaskConversationMessage] = []
        for turn in reversed(turns):
            messages.extend(
                (
                    TaskConversationMessage(
                        id=turn.client_message_id,
                        sequence=turn.sequence,
                        role="user",
                        content=turn.user_message,
                    ),
                    TaskConversationMessage(
                        id=f"{turn.client_message_id}:assistant",
                        sequence=turn.sequence,
                        role="assistant",
                        content=turn.assistant_reply,
                    ),
                )
            )
        canonical_state = (
            PreferenceState.model_validate(task.preference_state)
            if task.preference_state
            else migrate_legacy_state(task.state)
        )
        preference_state = canonical_state.model_dump(mode="json")
        preference_constraints = tuple(project_constraints(canonical_state))
        return UserTaskItem(
            id=task.id,
            task_type=task.task_type,
            status=task.status,
            title=task.title,
            state=self._current_ui_state(task, canonical_state),
            revision=task.revision,
            created_at=task.created_at,
            updated_at=task.updated_at,
            last_activity_at=task.last_activity_at,
            agent_release_id=task.agent_release_id,
            agent_release_assigned_at=task.agent_release_assigned_at,
            preference_state=preference_state,
            feedback_revision=canonical_state.consultation.listing_feedback.revision,
            preference_revision=task.preference_revision or 0,
            conversation_turn_sequence=task.conversation_turn_sequence or 0,
            conversation_messages=tuple(messages),
            preference_constraints=preference_constraints,
            is_guest=bool(task.is_guest),
            retention_expires_at=task.retention_expires_at,
        )


    def _to_capability_item(self, task):
        state = self.session.get(CapabilityTaskState, task.id)
        turns = self.session.scalars(select(CapabilityTurn).where(
            CapabilityTurn.task_id == task.id).order_by(CapabilityTurn.sequence.desc()).limit(50)).all()
        messages = []
        for turn in reversed(turns):
            messages.extend((TaskConversationMessage(id=turn.client_message_id, sequence=turn.sequence,
                                                     role="user", content=turn.user_message),
                             TaskConversationMessage(id=turn.client_message_id + ":assistant", sequence=turn.sequence,
                                                     role="assistant", content=turn.assistant_reply)))
        return UserTaskItem(id=task.id, task_type=task.task_type, status=task.status, title=task.title,
            state=scrub_media_state(task.state or {}), revision=task.revision,
            created_at=task.created_at, updated_at=task.updated_at, last_activity_at=task.last_activity_at,
            agent_release_id=task.agent_release_id, agent_release_assigned_at=task.agent_release_assigned_at,
            capability_state=state.payload if state else {}, capability_revision=state.revision if state else 0,
            preference_state={}, preference_revision=0, preference_constraints=(),
            conversation_turn_sequence=task.conversation_turn_sequence, conversation_messages=tuple(messages),
            is_guest=bool(task.is_guest), retention_expires_at=task.retention_expires_at)

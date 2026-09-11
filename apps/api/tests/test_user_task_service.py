from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from api.domain.user_tasks import UserTaskUpdate
from api.persistence.models import UserTask
from api.services.user_tasks import (
    UserTaskNotFoundError,
    UserTaskRevisionConflictError,
    UserTaskService,
)


def _task(*, revision: int = 1) -> UserTask:
    now = datetime.now(UTC)
    return UserTask(
        id=uuid4(),
        user_id="user-a",
        task_type="find_home",
        status="active",
        title="NUS 附近合租",
        state={"messages": []},
        revision=revision,
        created_at=now,
        updated_at=now,
        last_activity_at=now,
    )


def test_update_replaces_snapshot_and_increments_revision() -> None:
    task = _task()
    session = MagicMock(spec=Session)
    session.scalar.return_value = task

    result = UserTaskService(session).update(
        "user-a",
        task.id,
        UserTaskUpdate(
            state={"messages": [{"role": "user", "text": "预算 1500"}]},
            expected_revision=1,
        ),
    )

    assert result.revision == 2
    assert result.state["messages"][0]["text"] == "预算 1500"


def test_update_rejects_stale_revision_without_mutation() -> None:
    task = _task(revision=3)
    session = MagicMock(spec=Session)
    session.scalar.return_value = task

    with pytest.raises(UserTaskRevisionConflictError):
        UserTaskService(session).update(
            "user-a", task.id, UserTaskUpdate(state={}, expected_revision=2)
        )

    assert task.revision == 3
    assert task.state == {"messages": []}


def test_get_does_not_return_an_unowned_task() -> None:
    session = MagicMock(spec=Session)
    session.scalar.return_value = None

    with pytest.raises(UserTaskNotFoundError):
        UserTaskService(session).get("user-b", uuid4())

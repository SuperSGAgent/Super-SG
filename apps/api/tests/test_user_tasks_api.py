from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient

from api.config import settings
from api.domain.user_tasks import UserTaskItem, UserTaskList
from api.main import app
from api.routes import user_tasks as user_tasks_route
from api.services.user_tasks import (
    UserTaskNotFoundError,
    UserTaskRevisionConflictError,
    UserTaskService,
)

ISSUER = "https://issuer.example.test"
AUDIENCE = "super-sg-api"
KEY = "test-only-verification-key-with-sufficient-length"
USER_ID = "authenticated-user-42"
TASK_ID = uuid4()
NOW = datetime.now(UTC)


@pytest.fixture(autouse=True)
def configured_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "JWT_TRUSTED_ISSUER", ISSUER)
    monkeypatch.setattr(settings, "JWT_TRUSTED_AUDIENCE", AUDIENCE)
    monkeypatch.setattr(settings, "JWT_SIGNATURE_ALGORITHM", "HS256")
    monkeypatch.setattr(settings, "JWT_VERIFICATION_KEY", KEY)
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def _token(subject: str = USER_ID) -> str:
    return jwt.encode(
        {
            "sub": subject,
            "iss": ISSUER,
            "aud": AUDIENCE,
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        KEY,
        algorithm="HS256",
    )


def _headers(subject: str = USER_ID) -> dict[str, str]:
    return {"Authorization": f"Bearer {_token(subject)}"}


def _item(**overrides: Any) -> UserTaskItem:
    values: dict[str, Any] = {
        "id": TASK_ID,
        "task_type": "find_home",
        "status": "active",
        "title": "NUS 附近合租",
        "state": {"messages": [{"role": "user", "text": "NUS 附近"}]},
        "revision": 1,
        "created_at": NOW,
        "updated_at": NOW,
        "last_activity_at": NOW,
    }
    values.update(overrides)
    return UserTaskItem(**values)


def _mock_service() -> MagicMock:
    return MagicMock(spec=UserTaskService)


def test_create_scopes_task_to_authenticated_subject(monkeypatch: pytest.MonkeyPatch) -> None:
    mock = _mock_service()
    mock.create.return_value = _item()
    monkeypatch.setattr(user_tasks_route, "UserTaskService", lambda _session: mock)

    response = TestClient(app).post(
        "/api/v1/user-tasks",
        json={"task_type": "find_home", "title": "NUS 附近合租", "state": {}},
        headers=_headers(),
    )

    assert response.status_code == 201
    assert response.json()["id"] == str(TASK_ID)
    assert mock.create.call_args.args[0] == USER_ID
    assert mock.create.call_args.kwargs == {"is_guest": False}


def test_create_marks_supabase_anonymous_task_as_guest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock = _mock_service()
    mock.create.return_value = _item(is_guest=True, retention_expires_at=NOW)
    monkeypatch.setattr(user_tasks_route, "UserTaskService", lambda _session: mock)
    access_token = jwt.encode(
        {
            "sub": "anonymous-user",
            "iss": ISSUER,
            "aud": AUDIENCE,
            "role": "authenticated",
            "is_anonymous": True,
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        KEY,
        algorithm="HS256",
    )
    response = TestClient(app).post(
        "/api/v1/user-tasks",
        json={"task_type": "find_home", "title": "Guest search", "state": {}},
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert response.status_code == 201
    assert mock.create.call_args.kwargs == {"is_guest": True}


def test_list_only_requests_authenticated_subject(monkeypatch: pytest.MonkeyPatch) -> None:
    mock = _mock_service()
    mock.list_for_user.return_value = UserTaskList(items=(_item(),))
    monkeypatch.setattr(user_tasks_route, "UserTaskService", lambda _session: mock)

    response = TestClient(app).get(
        "/api/v1/user-tasks?task_type=find_home&status=active", headers=_headers()
    )

    assert response.status_code == 200
    assert len(response.json()["items"]) == 1
    mock.list_for_user.assert_called_once_with(
        USER_ID, task_type="find_home", status="active"
    )


def test_get_hides_other_users_task_as_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    mock = _mock_service()
    mock.get.side_effect = UserTaskNotFoundError
    monkeypatch.setattr(user_tasks_route, "UserTaskService", lambda _session: mock)

    response = TestClient(app).get(
        f"/api/v1/user-tasks/{TASK_ID}", headers=_headers("another-user")
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "USER_TASK.NOT_FOUND"


def test_update_returns_conflict_for_stale_revision(monkeypatch: pytest.MonkeyPatch) -> None:
    mock = _mock_service()
    mock.update.side_effect = UserTaskRevisionConflictError
    monkeypatch.setattr(user_tasks_route, "UserTaskService", lambda _session: mock)

    response = TestClient(app).put(
        f"/api/v1/user-tasks/{TASK_ID}",
        json={"state": {"messages": []}, "expected_revision": 1},
        headers=_headers(),
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "USER_TASK.REVISION_CONFLICT"


def test_task_endpoints_require_authentication() -> None:
    client = TestClient(app)
    assert client.get("/api/v1/user-tasks").status_code == 401
    assert client.post(
        "/api/v1/user-tasks",
        json={"task_type": "find_home", "title": "Task", "state": {}},
    ).status_code == 401


def test_progress_requires_auth_exact_message_and_uses_noncacheable_typed_view(monkeypatch):
    from api.domain.conversation_progress import ConversationProgress
    from api.services import conversation_progress as progress_module
    seen = []
    def read(session, **kwargs):
        seen.append(kwargs)
        return ConversationProgress(stage="checking_travel")
    monkeypatch.setattr(progress_module, "conversation_progress", read)
    client = TestClient(app)
    path = f"/api/v1/user-tasks/{TASK_ID}/conversation-progress"
    assert client.get(path + "?client_message_id=mine").status_code == 401
    assert client.get(path, headers=_headers()).status_code == 422
    response = client.get(path + "?client_message_id=mine", headers=_headers())
    assert response.json() == {"stage": "checking_travel"}
    assert response.headers["cache-control"] == "private, no-store"
    assert seen == [{"user_id": USER_ID, "task_id": TASK_ID, "client_message_id": "mine"}]

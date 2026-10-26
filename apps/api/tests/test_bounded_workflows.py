from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from api.config import settings
from api.domain.preferences import (
    PreferenceField,
    PreferenceState,
    PreferenceStrength,
    PreferenceValue,
)
from api.domain.workflows import (
    ToolParameterError,
    ToolPermissionError,
    ToolRunStatus,
    UnknownToolError,
    WorkflowBudgetError,
    WorkflowInProgressError,
    WorkflowPhase,
    WorkflowTransitionError,
)
from api.main import app
from api.persistence.models import Base, RentalWorkflowToolRun, UserTask
from api.routes import workflows as workflow_routes
from api.services.rental_search import search_request_for_preferences
from api.services.workflows import RentalWorkflowService

ISSUER = "https://issuer.example.test"
AUDIENCE = "super-sg-api"
KEY = "test-only-verification-key-with-sufficient-length"
USER_ID = "workflow-user"


@pytest.fixture(scope="module")
def postgres_engine() -> Iterator[Engine]:
    database_url = os.getenv(
        "TEST_DATABASE_URL",
        os.getenv(
            "DATABASE_URL",
            "postgresql+psycopg://postgres:postgres@127.0.0.1:54322/postgres",
        ),
    ).replace("postgresql://", "postgresql+psycopg://", 1)
    admin_engine = create_engine(database_url, connect_args={"connect_timeout": 2})
    schema = f"m04_test_{uuid4().hex}"
    with admin_engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(
        database_url,
        connect_args={"options": f"-csearch_path={schema}", "connect_timeout": 2},
    )
    try:
        Base.metadata.create_all(engine)
        yield engine
    finally:
        engine.dispose()
        with admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        admin_engine.dispose()


def _task(session: Session, *, user_id: str = USER_ID, revision: int = 0) -> UserTask:
    task = UserTask(
        user_id=user_id,
        task_type="find_home",
        status="active",
        title="Workflow test",
        state={},
        revision=1,
        preference_state={
            "revision": revision,
            "profile": "general",
            "values": [],
            "pending_clarifications": [],
        },
        preference_revision=revision,
        conversation_turn_sequence=0,
    )
    session.add(task)
    session.flush()
    return task


def _start(
    session: Session,
    task_id: UUID,
    *,
    message_id: str = "msg-1",
    lease_owner: str = "api-a",
    max_calls: int = 2,
):
    return (
        RentalWorkflowService(session)
        .start(
            user_id=USER_ID,
            task_id=task_id,
            client_message_id=message_id,
            request_hash=(message_id.encode().hex() + "0" * 64)[:64],
            expected_preference_revision=0,
            release_id=None,
            max_tool_calls=max_calls,
            time_budget_ms=30_000,
            lease_owner=lease_owner,
            lease_seconds=30,
        )
        .run
    )


def test_phase_machine_rejects_invalid_transition(postgres_engine: Engine) -> None:
    with Session(postgres_engine) as session, session.begin():
        task = _task(session)
        run = _start(session, task.id)
        with pytest.raises(WorkflowTransitionError):
            RentalWorkflowService(session).transition(
                run, WorkflowPhase.COMPARING, reason="invalid skip"
            )


def test_tool_registry_rejects_unknown_permission_phase_and_parameters(
    postgres_engine: Engine,
) -> None:
    with Session(postgres_engine) as session, session.begin():
        task = _task(session)
        run = _start(session, task.id)
        service = RentalWorkflowService(session)
        service.transition(run, WorkflowPhase.VALIDATING, reason="test")

        with pytest.raises(UnknownToolError):
            service.authorize_tool(
                run,
                tool_name="database.raw_sql",
                proposal_id="unknown",
                parameters={},
                permissions={"listing:search"},
                expected_preference_revision=0,
            )
        with pytest.raises(ToolPermissionError):
            service.authorize_tool(
                run,
                tool_name="preferences.apply_patch",
                proposal_id="forbidden",
                parameters={"patch": {}},
                permissions=set(),
                expected_preference_revision=0,
            )
        with pytest.raises(ToolParameterError):
            service.authorize_tool(
                run,
                tool_name="preferences.apply_patch",
                proposal_id="bad-parameters",
                parameters={"patch": {}, "unexpected": True},
                permissions={"listing:search"},
                expected_preference_revision=0,
            )
        with pytest.raises(WorkflowTransitionError):
            service.authorize_tool(
                run,
                tool_name="preferences.snapshot",
                proposal_id="wrong-phase",
                parameters={},
                permissions={"listing:search"},
                expected_preference_revision=0,
            )


def test_failed_parent_closes_running_children_and_releases_their_leases(postgres_engine: Engine) -> None:
    with Session(postgres_engine) as session, session.begin():
        task = _task(session)
        run = _start(session, task.id)
        service = RentalWorkflowService(session)
        service.transition(run, WorkflowPhase.VALIDATING, reason='test')
        tool = service.authorize_tool(run, tool_name='listings.detail', proposal_id='detail',
            parameters={'listing_id': str(uuid4())}, permissions={'listing:search'},
            expected_preference_revision=0)
        assert tool.status == 'running'
        service.transition(run, WorkflowPhase.FAILED, reason='WORKFLOW.BUDGET_EXHAUSTED')
        assert tool.status == 'failed' and tool.completed_at is not None
        assert tool.lease_owner is None and tool.lease_expires_at is None
        assert tool.error_code == 'WORKFLOW.PARENT_TERMINATED' and not tool.retryable


def test_tool_idempotency_and_call_budget(postgres_engine: Engine) -> None:
    with Session(postgres_engine) as session, session.begin():
        task = _task(session)
        run = _start(session, task.id, max_calls=1)
        service = RentalWorkflowService(session)
        service.transition(run, WorkflowPhase.VALIDATING, reason="test")
        arguments = {"patch": {"base_revision": 0, "operations": []}}
        first = service.authorize_tool(
            run,
            tool_name="preferences.apply_patch",
            proposal_id="same-proposal",
            parameters=arguments,
            permissions={"listing:search"},
            expected_preference_revision=0,
        )
        replay = service.authorize_tool(
            run,
            tool_name="preferences.apply_patch",
            proposal_id="same-proposal",
            parameters=arguments,
            permissions={"listing:search"},
            expected_preference_revision=0,
        )
        assert replay.id == first.id
        assert run.tool_calls_used == 1
        with pytest.raises(WorkflowBudgetError):
            service.authorize_tool(
                run,
                tool_name="preferences.apply_patch",
                proposal_id="second-proposal",
                parameters=arguments,
                permissions={"listing:search"},
                expected_preference_revision=0,
            )


def test_canonical_preferences_build_a_bounded_search_request() -> None:
    state = PreferenceState(
        revision=3,
        values=(
            PreferenceValue(
                field=PreferenceField.LOCATION_AREA,
                value="Toa Payoh",
                strength=PreferenceStrength.HARD,
                source_message_id="msg-1",
                evidence_text="大巴窑",
            ),
            PreferenceValue(
                field=PreferenceField.BUDGET_MAX_MONTHLY_SGD,
                value=1800,
                strength=PreferenceStrength.HARD,
                source_message_id="msg-2",
                evidence_text="预算 1800",
            ),
            PreferenceValue(
                field=PreferenceField.RENTAL_MODE,
                value="shared",
                strength=PreferenceStrength.SOFT,
                source_message_id="msg-3",
                evidence_text="合租",
            ),
        ),
    )
    request = search_request_for_preferences(state)
    assert request.locations == ("Toa Payoh",)
    assert request.rental_mode == "shared"
    assert request.limit == 50
    assert request.criteria[0].type == "maximum_monthly_rent_sgd"
    assert request.criteria[0].target == 1800


def test_run_live_lease_blocks_duplicate_and_expired_lease_reclaims_identity(
    postgres_engine: Engine,
) -> None:
    with Session(postgres_engine) as session, session.begin():
        task = _task(session)
        run = _start(session, task.id, message_id="lease-msg")
        with pytest.raises(WorkflowInProgressError):
            _start(
                session,
                task.id,
                message_id="lease-msg",
                lease_owner="api-b",
            )
        run.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        task_id = task.id
        run_id = run.id
    with Session(postgres_engine) as session, session.begin():
        reclaimed = _start(
            session,
            task_id,
            message_id="lease-msg",
            lease_owner="api-b",
        )
        assert reclaimed.id == run_id
        assert reclaimed.attempt_count == 2
        assert reclaimed.lease_owner == "api-b"


def test_async_result_is_stale_after_preference_revision_changes(
    postgres_engine: Engine,
) -> None:
    with Session(postgres_engine) as session, session.begin():
        task = _task(session)
        run = _start(session, task.id, message_id="stale-msg")
        service = RentalWorkflowService(session)
        service.transition(run, WorkflowPhase.VALIDATING, reason="test")
        service.transition(run, WorkflowPhase.QUERYING, reason="test")
        queued = service.authorize_tool(
            run,
            tool_name="preferences.snapshot",
            proposal_id="snapshot",
            parameters={},
            permissions={"listing:search"},
            expected_preference_revision=0,
        )
        queued_id = queued.id
        task_id = task.id

    with Session(postgres_engine) as session, session.begin():
        claimed = RentalWorkflowService(session).claim_async_tool(
            worker_id="worker-a", lease_seconds=30
        )
        assert claimed is not None and claimed.id == queued_id

    with Session(postgres_engine) as session, session.begin():
        task = session.get(UserTask, task_id)
        assert task is not None
        task.preference_revision = 1

    with Session(postgres_engine) as session, session.begin():
        status = RentalWorkflowService(session).complete_async_tool(
            tool_run_id=queued_id,
            worker_id="worker-a",
            result={"must_not_be_current": True},
        )
        assert status == ToolRunStatus.STALE
        stored = session.get(RentalWorkflowToolRun, queued_id)
        assert stored is not None
        assert stored.result == {}
        assert stored.result_preference_revision == 1


def test_async_claim_can_isolate_route_queue(postgres_engine: Engine) -> None:
    with Session(postgres_engine) as session, session.begin():
        task = _task(session)
        run = _start(session, task.id, message_id="isolated-queue")
        service = RentalWorkflowService(session)
        service.transition(run, WorkflowPhase.VALIDATING, reason="test")
        service.transition(run, WorkflowPhase.QUERYING, reason="test")
        queued = service.authorize_tool(
            run,
            tool_name="preferences.snapshot",
            proposal_id="snapshot",
            parameters={},
            permissions={"listing:search"},
            expected_preference_revision=0,
        )
        queued_id = queued.id

    with Session(postgres_engine) as session, session.begin():
        service = RentalWorkflowService(session)
        assert (
            service.claim_async_tool(
                worker_id="route-worker",
                lease_seconds=30,
                tool_names={"routes.calculate_commutes"},
            )
            is None
        )
        claimed = service.claim_async_tool(
            worker_id="general-worker",
            lease_seconds=30,
            tool_names={"preferences.snapshot"},
        )
        assert claimed is not None and claimed.id == queued_id


def test_expired_tool_lease_is_reclaimed_and_admin_cancel_prevents_claim(
    postgres_engine: Engine,
) -> None:
    with Session(postgres_engine) as session, session.begin():
        task = _task(session)
        run = _start(session, task.id, message_id="worker-msg")
        service = RentalWorkflowService(session)
        service.transition(run, WorkflowPhase.VALIDATING, reason="test")
        service.transition(run, WorkflowPhase.QUERYING, reason="test")
        queued = service.authorize_tool(
            run,
            tool_name="preferences.snapshot",
            proposal_id="recoverable",
            parameters={},
            permissions={"listing:search"},
            expected_preference_revision=0,
        )
        queued_id = queued.id

    with Session(postgres_engine) as session, session.begin():
        claimed = RentalWorkflowService(session).claim_async_tool(
            worker_id="dead-worker", lease_seconds=30
        )
        assert claimed is not None
        claimed.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)

    with Session(postgres_engine) as session, session.begin():
        reclaimed = RentalWorkflowService(session).claim_async_tool(
            worker_id="replacement-worker", lease_seconds=30
        )
        assert reclaimed is not None and reclaimed.id == queued_id
        assert reclaimed.attempt_count == 2

    with Session(postgres_engine) as session, session.begin():
        service = RentalWorkflowService(session)
        service.fail_async_tool(
            tool_run_id=queued_id,
            worker_id="replacement-worker",
            code="WORKFLOW.TEMPORARY",
            detail="temporary",
            retryable=True,
        )
        service.cancel_tool(queued_id, actor="admin-user")

    with Session(postgres_engine) as session, session.begin():
        assert (
            RentalWorkflowService(session).claim_async_tool(
                worker_id="another-worker", lease_seconds=30
            )
            is None
        )
        stored = session.get(RentalWorkflowToolRun, queued_id)
        assert stored is not None and stored.status == ToolRunStatus.CANCELLED.value


def _token(subject: str, permissions: list[str]) -> str:
    return jwt.encode(
        {
            "sub": subject,
            "iss": ISSUER,
            "aud": AUDIENCE,
            "exp": datetime.now(UTC) + timedelta(minutes=5),
            "permissions": permissions,
        },
        KEY,
        algorithm="HS256",
    )


def test_owner_event_replay_and_sse_resume(postgres_engine: Engine) -> None:
    with Session(postgres_engine) as session, session.begin():
        task = _task(session)
        run = _start(session, task.id, message_id="sse-msg")
        service = RentalWorkflowService(session)
        service.transition(run, WorkflowPhase.VALIDATING, reason="test")
        service.transition(run, WorkflowPhase.RESPONDING, reason="test")
        service.complete_run(
            run, response_payload={"reply": "done"}, resulting_preference_revision=0
        )
        run_id = run.id

    previous = {
        "JWT_TRUSTED_ISSUER": settings.JWT_TRUSTED_ISSUER,
        "JWT_TRUSTED_AUDIENCE": settings.JWT_TRUSTED_AUDIENCE,
        "JWT_SIGNATURE_ALGORITHM": settings.JWT_SIGNATURE_ALGORITHM,
        "JWT_VERIFICATION_KEY": settings.JWT_VERIFICATION_KEY,
        "LISTING_SEARCH_PERMISSION": settings.LISTING_SEARCH_PERMISSION,
    }
    previous_factory = workflow_routes.SessionFactory

    def session_override() -> Iterator[Session]:
        with Session(postgres_engine) as session:
            yield session

    settings.JWT_TRUSTED_ISSUER = ISSUER
    settings.JWT_TRUSTED_AUDIENCE = AUDIENCE
    settings.JWT_SIGNATURE_ALGORITHM = "HS256"
    settings.JWT_VERIFICATION_KEY = KEY
    settings.LISTING_SEARCH_PERMISSION = "listing:search"
    app.dependency_overrides[workflow_routes.workflow_session] = session_override
    workflow_routes.SessionFactory = sessionmaker(
        bind=postgres_engine, expire_on_commit=False
    )
    try:
        headers = {"Authorization": f"Bearer {_token(USER_ID, ['listing:search'])}"}
        client = TestClient(app)
        events = client.get(
            f"/api/v1/rental-workflows/{run_id}/events?after=1", headers=headers
        )
        assert events.status_code == 200
        assert all(item["sequence"] > 1 for item in events.json()["items"])
        streamed = client.get(
            f"/api/v1/rental-workflows/{run_id}/events/stream",
            headers={**headers, "Last-Event-ID": "1"},
        )
        assert streamed.status_code == 200
        assert "id: 1\n" not in streamed.text
        assert "event: phase.changed" in streamed.text

        foreign = client.get(
            f"/api/v1/rental-workflows/{run_id}",
            headers={
                "Authorization": f"Bearer {_token('other-user', ['listing:search'])}"
            },
        )
        assert foreign.status_code == 404
    finally:
        app.dependency_overrides.clear()
        workflow_routes.SessionFactory = previous_factory
        for name, value in previous.items():
            setattr(settings, name, value)


def test_admin_cancel_endpoint_requires_permission(postgres_engine: Engine) -> None:
    with Session(postgres_engine) as session, session.begin():
        task = _task(session)
        run = _start(session, task.id, message_id="admin-cancel-msg")
        service = RentalWorkflowService(session)
        service.transition(run, WorkflowPhase.VALIDATING, reason="test")
        service.transition(run, WorkflowPhase.QUERYING, reason="test")
        queued = service.authorize_tool(
            run,
            tool_name="preferences.snapshot",
            proposal_id="cancel-me",
            parameters={},
            permissions={"listing:search"},
            expected_preference_revision=0,
        )
        tool_run_id = queued.id

    previous = {
        "JWT_TRUSTED_ISSUER": settings.JWT_TRUSTED_ISSUER,
        "JWT_TRUSTED_AUDIENCE": settings.JWT_TRUSTED_AUDIENCE,
        "JWT_SIGNATURE_ALGORITHM": settings.JWT_SIGNATURE_ALGORITHM,
        "JWT_VERIFICATION_KEY": settings.JWT_VERIFICATION_KEY,
        "ADMIN_AUDIT_PERMISSION": settings.ADMIN_AUDIT_PERMISSION,
    }

    def session_override() -> Iterator[Session]:
        with Session(postgres_engine) as session:
            yield session

    settings.JWT_TRUSTED_ISSUER = ISSUER
    settings.JWT_TRUSTED_AUDIENCE = AUDIENCE
    settings.JWT_SIGNATURE_ALGORITHM = "HS256"
    settings.JWT_VERIFICATION_KEY = KEY
    settings.ADMIN_AUDIT_PERMISSION = "admin:audit"
    app.dependency_overrides[workflow_routes.workflow_session] = session_override
    try:
        client = TestClient(app)
        forbidden = client.post(
            f"/api/v1/admin/rental-workflows/tool-runs/{tool_run_id}/cancel",
            headers={"Authorization": f"Bearer {_token(USER_ID, ['listing:search'])}"},
        )
        assert forbidden.status_code == 403
        cancelled = client.post(
            f"/api/v1/admin/rental-workflows/tool-runs/{tool_run_id}/cancel",
            headers={
                "Authorization": f"Bearer {_token('admin-user', ['admin:audit'])}"
            },
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
    finally:
        app.dependency_overrides.clear()
        for name, value in previous.items():
            setattr(settings, name, value)

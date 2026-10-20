"""Isolated real PostgreSQL; synthetic facts, no external calls."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_owner_listing_postgres import engine as base_engine

from api.domain.preferences import (
    PreferenceClarification,
    PreferencePatch,
    PreferenceState,
    PreferenceValue,
    apply_preference_patch,
)
from api.domain.renter_memory import ForgetRequest, RememberRequest
from api.domain.user_tasks import UserTaskCreate
from api.main import app
from api.persistence.models import RenterPreferenceMemory, UserTask
from api.routes.user_tasks import user_task_session
from api.security.auth import AuthenticatedPrincipal, verify_access_token
from api.services.renter_memory import (
    MemoryConflictError,
    MemorySourceInvalidError,
    MemorySourceNotFoundError,
    RenterMemoryService,
)
from api.services.user_tasks import UserTaskService


@pytest.fixture(scope="module")
def engine():
    for db in base_engine.__wrapped__():
        script = ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
        with db.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            for rev in (
                "20261019_0038",
                "20261020_0039",
                "20261020_0040",
                "20261020_0041",
                "20261020_0042",
            ):
                script.get_revision(rev).module.upgrade()
        yield db


def source(session, owner):
    values = (
        PreferenceValue(
            field="cooking.required",
            value=True,
            strength="hard",
            source_message_id="confirmed",
            evidence_text="必须能做饭",
            evidence_span=(0, 6),
        ),
        PreferenceValue(
            field="budget.max_monthly_sgd",
            value=1500,
            strength="hard",
            source_message_id="budget",
            evidence_text="预算1500",
        ),
    )
    task = UserTask(
        user_id=owner,
        task_type="find_home",
        title="SPEC053 synthetic source",
        state={},
        preference_revision=2,
        preference_state=PreferenceState(revision=2, values=values).model_dump(
            mode="json"
        ),
    )
    session.add(task)
    session.flush()
    return task


def request(task_id, revision=0, preference_revision=2):
    return RememberRequest(
        task_id=task_id,
        expected_revision=revision,
        expected_preference_revision=preference_revision,
        fields=("cooking.required",),
    )


def test_save_reuse_forget_and_stale_resurrection(engine):
    with Session(engine) as s, s.begin():
        owner = uuid4().hex
        task = source(s, owner)
        service = RenterMemoryService(s)
        assert service.view(owner).entries == ()
        assert len(service.view(owner, task.id).eligible) == 1
        service.remember(owner, request(task.id))
        fresh = UserTaskService(s).create(
            owner, UserTaskCreate(task_type="find_home", title="Fresh")
        )
        state = PreferenceState.model_validate(fresh.preference_state)
        assert fresh.preference_revision == state.revision == 1
        assert len(state.values) == 1 and state.values[0].value is True
        assert state.values[0].source == "confirmed_memory" and state.values[
            0
        ].memory_origin.source_task_id == str(task.id)
        assert state.values[0].source_message_id == "confirmed"
        assert service.view(owner, fresh.id).eligible == ()
        result = service.forget(
            owner, ForgetRequest(expected_revision=1, fields=("cooking.required",))
        )
        assert result.revision == 2 and result.entries == ()
        assert s.get(RenterPreferenceMemory, owner).entries == {}
        new = UserTaskService(s).create(
            owner, UserTaskCreate(task_type="find_home", title="After forget")
        )
        assert new.preference_state["values"] == []
        assert (
            UserTaskService(s)
            .get(owner, fresh.id)
            .preference_state["values"][0]["value"]
            is True
        )
        with pytest.raises(MemoryConflictError):
            service.remember(owner, request(task.id))


def test_ownership_and_stale_source(engine):
    with Session(engine) as s, s.begin():
        owner = uuid4().hex
        task = source(s, owner)
        service = RenterMemoryService(s)
        with pytest.raises(MemoryConflictError):
            service.remember(owner, request(task.id, preference_revision=1))
        service.remember(owner, request(task.id))
        other = uuid4().hex
        assert service.view(other).entries == () and service.seed(other).values == ()
        with pytest.raises(MemorySourceNotFoundError):
            service.view(other, task.id)
        with pytest.raises(MemorySourceNotFoundError):
            service.remember(other, request(task.id))


def test_pending_legacy_and_guest_owner_sources_refused(engine):
    with Session(engine) as s, s.begin():
        owner = uuid4().hex
        task = source(s, owner)
        service = RenterMemoryService(s)
        state = PreferenceState.model_validate(task.preference_state)
        state.pending_clarifications = (
            PreferenceClarification(
                field="cooking.required",
                reason="待确认",
                source_message_id="pending",
                evidence_text="也许",
            ),
        )
        task.preference_state = state.model_dump(mode="json")
        assert service.view(owner, task.id).eligible == ()
        with pytest.raises(MemorySourceInvalidError):
            service.remember(owner, request(task.id))
        state.pending_clarifications = ()
        state.values = (
            state.values[0].model_copy(update={"source": "legacy_task_snapshot"}),
        )
        task.preference_state = state.model_dump(mode="json")
        with pytest.raises(MemorySourceInvalidError):
            service.remember(owner, request(task.id))
        for kind, guest in (("find_home", True), ("list_property", False)):
            new = UserTaskService(s).create(
                owner, UserTaskCreate(task_type=kind, title="No memory"), is_guest=guest
            )
            assert not new.preference_state.get("values")
            with pytest.raises(MemorySourceInvalidError):
                service.view(owner, new.id)


def test_task_edit_requires_explicit_save(engine):
    with Session(engine) as s, s.begin():
        owner = uuid4().hex
        task = source(s, owner)
        service = RenterMemoryService(s)
        service.remember(owner, request(task.id))
        fresh = UserTaskService(s).create(
            owner,
            UserTaskCreate(task_type="find_home", title="Override inherited fact"),
        )
        inherited = s.get(UserTask, fresh.id)
        message = "不需要做饭"
        patch = PreferencePatch.model_validate(
            {
                "base_revision": 1,
                "operations": [
                    {
                        "op": "set",
                        "field": "cooking.required",
                        "value": False,
                        "strength": "hard",
                        "source_message_id": "new-confirmation",
                        "evidence_text": message,
                    }
                ],
            }
        )
        state = apply_preference_patch(
            PreferenceState.model_validate(inherited.preference_state),
            patch,
            client_message_id="new-confirmation",
            user_message=message,
            proposed_profile=None,
        ).state
        assert (
            state.values[0].source == "user_message"
            and state.values[0].memory_origin is None
        )
        inherited.preference_state = state.model_dump(mode="json")
        inherited.preference_revision = state.revision
        assert service.view(owner).entries[0].preference.value is True
        service.remember(
            owner, request(fresh.id, revision=1, preference_revision=state.revision)
        )
        assert service.seed(owner).values[0].value is False


def test_two_tabs_serialize(engine):
    owner = uuid4().hex
    with Session(engine) as s, s.begin():
        task_id = source(s, owner).id
    barrier = Barrier(2)

    def write():
        with Session(engine) as s:
            barrier.wait()
            try:
                RenterMemoryService(s).remember(owner, request(task_id))
                s.commit()
                return "saved"
            except MemoryConflictError:
                s.rollback()
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(write) for _ in range(2)]
        assert sorted(f.result(timeout=20) for f in futures) == ["conflict", "saved"]


def test_api_auth_source_scoping_conflict_and_forget(engine):
    owner = uuid4().hex
    with Session(engine) as s, s.begin():
        task_id = source(s, owner).id

    def sessions():
        with Session(engine) as s:
            yield s

    app.dependency_overrides[user_task_session] = sessions
    client = TestClient(app)
    try:
        assert client.get("/api/v1/renter-memory").status_code == 401
        app.dependency_overrides[verify_access_token] = lambda: AuthenticatedPrincipal(
            subject=owner, claims={"role": "authenticated", "is_anonymous": True}
        )
        assert client.get("/api/v1/renter-memory").status_code == 403
        app.dependency_overrides[verify_access_token] = lambda: AuthenticatedPrincipal(
            subject=owner, claims={}
        )
        payload = request(task_id).model_dump(mode="json")
        assert client.put("/api/v1/renter-memory", json=payload).status_code == 200
        assert client.put("/api/v1/renter-memory", json=payload).status_code == 409
        assert (
            client.put(
                "/api/v1/renter-memory",
                json={**payload, "fields": ["budget.max_monthly_sgd"]},
            ).status_code
            == 422
        )
        assert (
            client.put(
                "/api/v1/renter-memory", json={**payload, "user_id": "other"}
            ).status_code
            == 422
        )
        app.dependency_overrides[verify_access_token] = lambda: AuthenticatedPrincipal(
            subject="other", claims={}
        )
        assert client.get(f"/api/v1/renter-memory?task_id={task_id}").status_code == 404
        app.dependency_overrides[verify_access_token] = lambda: AuthenticatedPrincipal(
            subject=owner, claims={}
        )
        result = client.post(
            "/api/v1/renter-memory/forget",
            json={"expected_revision": 1, "fields": ["cooking.required"]},
        )
        assert result.status_code == 200 and result.json()["entries"] == []
        with Session(engine) as s:
            assert s.get(RenterPreferenceMemory, owner).revision == 2
    finally:
        app.dependency_overrides.clear()


def test_private_table_and_populated_downgrade_refusal(engine):
    from sqlalchemy import text

    with Session(engine) as s, s.begin():
        owner = uuid4().hex
        task = source(s, owner)
        RenterMemoryService(s).remember(owner, request(task.id))
        assert (
            s.scalar(
                text(
                    "SELECT relrowsecurity FROM pg_class WHERE oid='renter_preference_memories'::regclass"
                )
            )
            is True
        )
        for role in ("anon", "authenticated"):
            if s.scalar(
                text("SELECT 1 FROM pg_roles WHERE rolname=:role"), {"role": role}
            ):
                assert not s.scalar(
                    text(
                        "SELECT has_table_privilege(:role,'renter_preference_memories','SELECT')"
                    ),
                    {"role": role},
                )
        script = ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
        with (
            Operations.context(MigrationContext.configure(s.connection())),
            pytest.raises(RuntimeError, match="populated renter memory"),
        ):
            script.get_revision("20261020_0042").module.downgrade()
        assert RenterMemoryService(s).view(owner).entries[0].preference.value is True

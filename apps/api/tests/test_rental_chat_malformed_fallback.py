import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from api.config import settings
from api.domain.preferences import (
    PreferenceField,
    PreferenceOperation,
    PreferencePatch,
    PreferenceState,
    PreferenceStrength,
    PreferenceValue,
)
from api.domain.search import ListingSearchResult
from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.llm.releases import environment_release
from api.main import app
from api.persistence.models import (
    Base,
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowRun,
    UserTask,
)
from api.routes import rental_chat
from api.services import rental_advisor
from api.services.rental_fallback import evidence_only_preference_fallback

ISSUER = "https://issuer.example.test"
AUDIENCE = "super-sg-api"
KEY = "test-only-verification-key-with-sufficient-length"
USER_ID = "malformed-fallback-user"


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
    schema = f"rental_fallback_test_{uuid4().hex}"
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


def _token() -> str:
    return jwt.encode(
        {
            "sub": USER_ID,
            "iss": ISSUER,
            "aud": AUDIENCE,
            "exp": datetime.now(UTC) + timedelta(minutes=5),
            "permissions": ["listing:search"],
        },
        KEY,
        algorithm="HS256",
    )


def test_malformed_model_fallback_extracts_only_grounded_nus_and_price() -> None:
    result = evidence_only_preference_fallback(
        message="你在NUS附近有没有比较便宜的房源。",
        client_message_id="msg-nus",
        state=PreferenceState(),
    )

    operations = {item.field: item for item in result.patch.operations}
    assert set(operations) == {
        PreferenceField.DESTINATION_SCHOOL,
        PreferenceField.PRIORITY,
    }
    assert operations[PreferenceField.DESTINATION_SCHOOL].value == "NUS"
    assert operations[PreferenceField.DESTINATION_SCHOOL].evidence_text == "NUS"
    assert operations[PreferenceField.PRIORITY].value == "price"
    assert operations[PreferenceField.PRIORITY].evidence_text == "比较便宜"
    assert all(item.source_message_id == "msg-nus" for item in operations.values())
    assert result.ready is False
    assert "房源" not in result.reply or "筛选" in result.reply


def test_malformed_model_fallback_preserves_existing_location_without_inventing() -> (
    None
):
    state = PreferenceState(
        revision=4,
        values=(
            PreferenceValue(
                field=PreferenceField.LOCATION_AREA,
                value="Clementi",
                strength="hard",
                source_message_id="old-msg",
                evidence_text="Clementi",
            ),
        ),
    )
    result = evidence_only_preference_fallback(
        message="有没有合租的？",
        client_message_id="msg-shared",
        state=state,
    )

    assert result.patch.base_revision == 4
    assert len(result.patch.operations) == 1
    assert result.patch.operations[0].field == PreferenceField.RENTAL_MODE
    assert result.patch.operations[0].value == "shared"
    assert result.patch.operations[0].evidence_text == "合租"
    assert result.ready is False


def test_malformed_model_fallback_uses_empty_patch_for_unrecognized_text() -> None:
    result = evidence_only_preference_fallback(
        message="你再想想看。",
        client_message_id="msg-unknown",
        state=PreferenceState(revision=2),
    )

    assert result.patch.base_revision == 2
    assert result.patch.operations == ()
    assert result.patch.clarifications == ()
    assert result.ready is False
    assert "原话和已有条件都已保留" in result.reply
    assert "不会当作已满足" in result.reply


def test_malformed_model_fallback_does_not_guess_conflicting_literal_values() -> None:
    result = evidence_only_preference_fallback(
        message="NUS 或 NTU 附近都可以，整租还是合租我还没决定，预算 000。",
        client_message_id="msg-ambiguous",
        state=PreferenceState(),
    )

    assert result.patch.operations == ()
    assert result.ready is False


def test_authoritative_api_completes_and_audits_malformed_model_fallback(
    postgres_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = sessionmaker(bind=postgres_engine, expire_on_commit=False)
    task_id = uuid4()
    with Session(postgres_engine) as session, session.begin():
        session.add(
            UserTask(
                id=task_id,
                user_id=USER_ID,
                task_type="find_home",
                status="active",
                title="Malformed fallback API test",
                state={},
                revision=1,
                preference_state=PreferenceState().model_dump(mode="json"),
                preference_revision=0,
                conversation_turn_sequence=0,
            )
        )

    class MalformedRuntime:
        def __init__(self, _release: object):
            pass

        def generate_structured(self, **_kwargs: object) -> object:
            raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE)

    monkeypatch.setattr(settings, "JWT_TRUSTED_ISSUER", ISSUER)
    monkeypatch.setattr(settings, "JWT_TRUSTED_AUDIENCE", AUDIENCE)
    monkeypatch.setattr(settings, "JWT_SIGNATURE_ALGORITHM", "HS256")
    monkeypatch.setattr(settings, "JWT_VERIFICATION_KEY", KEY)
    monkeypatch.setattr(settings, "LISTING_SEARCH_PERMISSION", "listing:search")
    monkeypatch.setattr(rental_chat, "SessionFactory", factory)
    monkeypatch.setattr(rental_chat, "AgentRuntime", MalformedRuntime)
    monkeypatch.setattr(
        rental_chat,
        "resolve_agent_release_plan",
        lambda *_args, **_kwargs: SimpleNamespace(
            served=environment_release(),
            rollout_id=None,
            mode=None,
            shadow=None,
        ),
    )
    monkeypatch.setattr(
        rental_advisor,
        "search_listings",
        lambda *_args, **_kwargs: ListingSearchResult(
            rule_set_version="m05-search-v1", total=0, listings=()
        ),
    )
    response = TestClient(app).post(
        "/api/v1/rental-chat",
        headers={"Authorization": f"Bearer {_token()}"},
        json={
            "task_id": str(task_id),
            "client_message_id": "msg-nus-malformed",
            "base_preference_revision": 0,
            "message": "你在NUS附近有没有比较便宜的房源。",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["fallback_used"] is True
    assert payload["preference_revision"] == 1
    values = {item["field"]: item for item in payload["preference_state"]["values"]}
    assert values["destination.school"]["value"] == "NUS"
    assert values["priority"]["value"] == "price"
    assert payload["ready"] is False
    # Internal search can run before readiness; the advisor must not expose cards
    # and asks only the next relevant question instead of the old fixed checklist.
    assert payload["recommendation"]["confirmed_matches"] == []
    assert payload["search_result"]["listings"] == []
    assert payload["advisor"]["action"] == "ask"
    assert len(payload["advisor"]["questions"]) == 1
    assert payload["advisor"]["questions"][0]["field"] == "rental_mode"
    assert "整租" in payload["reply"]

    with Session(postgres_engine) as session:
        turn = session.scalar(
            select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == task_id)
        )
        run = session.scalar(
            select(RentalWorkflowRun).where(RentalWorkflowRun.task_id == task_id)
        )
        events = session.scalars(
            select(RentalWorkflowEvent)
            .where(RentalWorkflowEvent.run_id == run.id)
            .order_by(RentalWorkflowEvent.sequence)
        ).all()
        assert turn is not None and turn.fallback_used is True
        assert run is not None and run.status == "completed"
        fallback_events = [
            item for item in events if item.event_type == "model.fallback_applied"
        ]
        assert len(fallback_events) == 1
        assert fallback_events[0].payload == {
            "error_code": "LLM.MALFORMED_RESPONSE",
            "strategy": "evidence_only_v2",
            "issues": [{"path": "$", "reason": "invalid_response"}],
        }


def test_authoritative_api_falls_back_before_authorizing_ungrounded_patch(
    postgres_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = sessionmaker(bind=postgres_engine, expire_on_commit=False)
    task_id = uuid4()
    with Session(postgres_engine) as session, session.begin():
        session.add(
            UserTask(
                id=task_id,
                user_id=USER_ID,
                task_type="find_home",
                status="active",
                title="Ungrounded fallback API test",
                state={},
                revision=1,
                preference_state=PreferenceState().model_dump(mode="json"),
                preference_revision=0,
                conversation_turn_sequence=0,
            )
        )

    ungrounded = rental_chat.RentalPatchModelOutput(
        reply="收到",
        patch=PreferencePatch(
            base_revision=0,
            operations=(
                PreferenceOperation(
                    op="set",
                    field=PreferenceField.DESTINATION_SCHOOL,
                    value="NTU",
                    strength=PreferenceStrength.HARD,
                    source_message_id="msg-ungrounded",
                    evidence_text="NTU",
                ),
            ),
        ),
        ready=True,
    )

    class UngroundedRuntime:
        def __init__(self, _release: object):
            pass

        def generate_structured(self, **_kwargs: object) -> object:
            return SimpleNamespace(
                value=ungrounded,
                generation=GenerationResult(
                    content="{}",
                    model="test-provider-model",
                    usage=GenerationUsage(total_tokens=12),
                ),
                fallback_used=False,
            )

    monkeypatch.setattr(settings, "JWT_TRUSTED_ISSUER", ISSUER)
    monkeypatch.setattr(settings, "JWT_TRUSTED_AUDIENCE", AUDIENCE)
    monkeypatch.setattr(settings, "JWT_SIGNATURE_ALGORITHM", "HS256")
    monkeypatch.setattr(settings, "JWT_VERIFICATION_KEY", KEY)
    monkeypatch.setattr(settings, "LISTING_SEARCH_PERMISSION", "listing:search")
    monkeypatch.setattr(rental_chat, "SessionFactory", factory)
    monkeypatch.setattr(rental_chat, "AgentRuntime", UngroundedRuntime)
    monkeypatch.setattr(
        rental_chat,
        "resolve_agent_release_plan",
        lambda *_args, **_kwargs: SimpleNamespace(
            served=environment_release(),
            rollout_id=None,
            mode=None,
            shadow=None,
        ),
    )
    monkeypatch.setattr(
        rental_advisor,
        "search_listings",
        lambda *_args, **_kwargs: ListingSearchResult(
            rule_set_version="m05-search-v1", total=0, listings=()
        ),
    )
    response = TestClient(app).post(
        "/api/v1/rental-chat",
        headers={"Authorization": f"Bearer {_token()}"},
        json={
            "task_id": str(task_id),
            "client_message_id": "msg-ungrounded",
            "base_preference_revision": 0,
            "message": "你在NUS附近有没有比较便宜的房源。",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["fallback_used"] is True
    values = {item["field"]: item for item in payload["preference_state"]["values"]}
    assert values["destination.school"]["value"] == "NUS"
    assert "NTU" not in {item["value"] for item in values.values()}
    with Session(postgres_engine) as session:
        run = session.scalar(
            select(RentalWorkflowRun).where(RentalWorkflowRun.task_id == task_id)
        )
        events = session.scalars(
            select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id == run.id,
                RentalWorkflowEvent.event_type == "model.fallback_applied",
            )
        ).all()
        assert len(events) == 1
        assert events[0].payload["error_code"] == "PREFERENCE.PATCH_REJECTED"


@pytest.mark.parametrize("failure_kind", ["malformed", "rejected"])
def test_screenshot_api_roundtrip_replay_corrections_and_unparsed_feedback(
    postgres_engine,
    monkeypatch,
    failure_kind,
):
    factory = sessionmaker(bind=postgres_engine, expire_on_commit=False)
    task_id = uuid4()
    with factory.begin() as session:
        session.add(
            UserTask(
                id=task_id,
                user_id=USER_ID,
                task_type="find_home",
                status="active",
                title="Screenshot repair test",
                state={},
                revision=1,
                preference_state=PreferenceState().model_dump(mode="json"),
                preference_revision=0,
                conversation_turn_sequence=0,
            )
        )
    calls = []

    class FailingRuntime:
        def __init__(self, _release):
            pass

        def generate_structured(self, **kwargs):
            calls.append(kwargs)
            if failure_kind == "malformed":
                raise LLMRuntimeError(
                    LLMErrorCode.MALFORMED_RESPONSE,
                    validation_issues=(
                        {"path": "patch.operations.0", "reason": "invalid_value"},
                    ),
                )
            return SimpleNamespace(
                value=rental_chat.RentalPatchModelOutput(
                    reply="untrusted", patch=PreferencePatch(base_revision=999)
                ),
                generation=GenerationResult(
                    content="private-output",
                    model="test-model",
                    usage=GenerationUsage(),
                ),
                fallback_used=False,
            )

    for name, value in {
        "JWT_TRUSTED_ISSUER": ISSUER,
        "JWT_TRUSTED_AUDIENCE": AUDIENCE,
        "JWT_SIGNATURE_ALGORITHM": "HS256",
        "JWT_VERIFICATION_KEY": KEY,
        "LISTING_SEARCH_PERMISSION": "listing:search",
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(rental_chat, "SessionFactory", factory)
    monkeypatch.setattr(rental_chat, "AgentRuntime", FailingRuntime)
    monkeypatch.setattr(
        rental_chat,
        "resolve_agent_release_plan",
        lambda *_a, **_k: SimpleNamespace(
            served=environment_release(), rollout_id=None, mode=None, shadow=None
        ),
    )
    searches = []

    def search(_session, request, *, excluded_listing_ids=()):
        assert excluded_listing_ids == ()
        searches.append(request)
        return ListingSearchResult(
            rule_set_version="m05-search-v1", total=0, listings=()
        )

    monkeypatch.setattr(rental_advisor, "search_listings", search)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {_token()}"}
    messages = [
        "一家三口想整租两房",
        "想住大巴窑附近，预算3000左右",
        "想住大巴窑附近，预算3000左右",
        "区域改成宏茂桥，最多3500",
        "你再想想看。",
        "你再想想看。",
    ]
    for index, message in enumerate(messages):
        body = {
            "task_id": str(task_id),
            "client_message_id": f"repair-{index}",
            "base_preference_revision": index,
            "message": message,
        }
        response = client.post("/api/v1/rental-chat", headers=headers, json=body)
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["preference_revision"] == index + 1
        assert payload["fallback_used"]
        values = {item["field"]: item for item in payload["preference_state"]["values"]}
        assert values["household.occupants"]["value"] == 3
        assert values["bedrooms.minimum"]["value"] == 2
        assert payload["profile"] == "family"
        if index in (1, 2):
            assert payload["ready"]
            assert payload["advisor"]["action"] == "no_suitable_candidates"
            assert payload["recommendation"]["confirmed_matches"] == []
            assert values["location.area"]["value"] == "大巴窑"
            assert values["budget.max_monthly_sgd"]["strength"] == "soft"
            assert payload["recommendation"] is not None
            assert "还没完全理解清楚" not in payload["reply"]
            assert payload["extraction_status"] == "rules"
            assert "你主要想住在哪个区域" not in payload["reply"]
        if index >= 3:
            assert values["location.area"]["value"] == "宏茂桥"
            assert values["budget.max_monthly_sgd"]["value"] == 3500
            assert values["budget.max_monthly_sgd"]["strength"] == "hard"
        if index >= 4:
            assert payload["extraction_status"] == "unparsed"
            # Existing confirmed needs still permit an internal query. Empty
            # inventory yields advice, never an invented match or repeated field.
            assert payload["advisor"]["action"] == "no_suitable_candidates"
            assert payload["advisor"]["questions"] == []
            assert payload["recommendation"]["confirmed_matches"] == []
            assert payload["search_result"]["listings"] == []
            assert "原话和已有条件都已保留" in payload["reply"]
            assert "不会当作已满足" in payload["reply"]
            assert "你主要想住在哪个区域" not in payload["reply"]
        if index == 5:
            assert "不会继续重复追问" in payload["reply"]
        replay = client.post("/api/v1/rental-chat", headers=headers, json=body)
        assert replay.status_code == 200
        assert replay.json() == payload | {"replayed": True}
        assert len(calls) == index + 1
        assert len(searches) == index + 1
    assert len(searches) == len(messages)
    with factory() as session:
        turns = session.scalars(
            select(RentalPreferenceTurn)
            .where(RentalPreferenceTurn.task_id == task_id)
            .order_by(RentalPreferenceTurn.sequence)
        ).all()
        assert len(turns) == 6
        assert "还没完全理解清楚" not in turns[1].assistant_reply
        assert turns[1].response_payload["extraction_status"] == "rules"
        assert (
            turns[-1].preference_state["values"] == turns[3].preference_state["values"]
        )
        events = session.scalars(
            select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id == turns[0].workflow_run_id,
                RentalWorkflowEvent.event_type == "model.fallback_applied",
            )
        ).all()
        assert len(events) == 1 and events[0].payload["issues"]
        assert "private-output" not in str(events[0].payload)


@pytest.mark.parametrize("failure_stage", ["generation", "recovery", "commit"])
def test_internal_failure_finishes_run_rolls_back_and_allows_idempotent_retry(
    postgres_engine: Engine, monkeypatch: pytest.MonkeyPatch, failure_stage: str
) -> None:
    factory = sessionmaker(bind=postgres_engine, expire_on_commit=False)
    task_id = uuid4()
    with factory.begin() as session:
        session.add(UserTask(
            id=task_id, user_id=USER_ID, task_type="find_home", status="active",
            title="SPEC064 fault injection", state={}, revision=1,
            preference_state=PreferenceState().model_dump(mode="json"),
            preference_revision=0, conversation_turn_sequence=0,
        ))
    for name, value in {
        "JWT_TRUSTED_ISSUER": ISSUER, "JWT_TRUSTED_AUDIENCE": AUDIENCE,
        "JWT_SIGNATURE_ALGORITHM": "HS256", "JWT_VERIFICATION_KEY": KEY,
        "LISTING_SEARCH_PERMISSION": "listing:search",
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(rental_chat, "SessionFactory", factory)
    monkeypatch.setattr(rental_chat, "resolve_agent_release_plan", lambda *a, **kw:
        SimpleNamespace(served=environment_release(), rollout_id=None, mode=None, shadow=None))
    message = "想在NUS附近租房，预算最多2000"
    output = rental_chat.RentalPatchModelOutput(
        reply="收到", patch=evidence_only_preference_fallback(
            message=message, client_message_id="fault", state=PreferenceState()
        ).patch,
    )
    armed = True
    def fault():
        nonlocal armed
        if armed:
            armed = False
            # The actual incident was a strict-patch constructor error.
            PreferencePatch.model_validate({"base_revision": "invalid private input"})
    class Runtime:
        def __init__(self, release):
            pass
        def generate_structured(self, **kwargs):
            if failure_stage == "generation":
                fault()
            return SimpleNamespace(value=output, fallback_used=False,
                generation=GenerationResult(content="{}", model="fixture", usage=GenerationUsage()))
    monkeypatch.setattr(rental_chat, "AgentRuntime", Runtime)
    recover = rental_chat.recover_model_preferences
    def recovery(*args, **kwargs):
        if failure_stage == "recovery":
            fault()
        return recover(*args, **kwargs)
    monkeypatch.setattr(rental_chat, "recover_model_preferences", recovery)
    complete = rental_chat.RentalWorkflowService.complete_run
    def completion(self, *args, **kwargs):
        if failure_stage == "commit":
            fault()
        return complete(self, *args, **kwargs)
    monkeypatch.setattr(rental_chat.RentalWorkflowService, "complete_run", completion)
    monkeypatch.setattr(rental_advisor, "search_listings", lambda *a, **kw:
        ListingSearchResult(rule_set_version="m05-search-v1", total=0, listings=()))
    client = TestClient(app)
    request = {"task_id": str(task_id), "client_message_id": "fault",
        "base_preference_revision": 0, "message": message}
    headers = {"Authorization": f"Bearer {_token()}"}
    failed = client.post("/api/v1/rental-chat", json=request, headers=headers)
    assert failed.status_code == 500
    assert failed.json() == {"detail": {"code": "WORKFLOW.INTERNAL_ERROR"}}
    assert "private input" not in failed.text
    with factory() as session:
        task = session.get(UserTask, task_id)
        assert task.preference_revision == 0
        assert task.conversation_turn_sequence == 0
        assert session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == task_id)) is None
        run = session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id == task_id))
        assert run.status == "failed" and run.last_error_retryable
        assert run.lease_owner is None and run.lease_expires_at is None
        events = list(session.scalars(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id == run.id)))
        if failure_stage != "generation":
            assert sum(e.event_type == "model.completed" for e in events) == 1
            assert sum(e.event_type == "preferences.proposed" for e in events) == 1
        assert not any(e.event_type == "preferences.committed" for e in events)
        run_id = run.id
    retried = client.post("/api/v1/rental-chat", json=request, headers=headers)
    assert retried.status_code == 200, retried.text
    with factory() as session:
        run = session.get(RentalWorkflowRun, run_id)
        assert run.status == "completed" and run.attempt_count == 2
        event_count = run.next_event_sequence
        assert session.get(UserTask, task_id).conversation_turn_sequence == 1
    replay = client.post("/api/v1/rental-chat", json=request, headers=headers)
    assert replay.status_code == 200 and replay.json()["replayed"]
    with factory() as session:
        assert session.get(RentalWorkflowRun, run_id).next_event_sequence == event_count
        assert session.get(UserTask, task_id).conversation_turn_sequence == 1


def test_stale_attempt_cannot_fail_a_new_workflow_lease(postgres_engine, monkeypatch):
    from api.services.workflows import RentalWorkflowService
    factory = sessionmaker(bind=postgres_engine, expire_on_commit=False)
    monkeypatch.setattr(rental_chat, "SessionFactory", factory)
    with factory.begin() as session:
        task = UserTask(user_id=USER_ID, task_type="find_home", status="active",
            title="Lease fencing fixture", state={}, revision=1,
            preference_state=PreferenceState().model_dump(mode="json"),
            preference_revision=0, conversation_turn_sequence=0)
        session.add(task)
        session.flush()
        run = RentalWorkflowService(session).start(user_id=USER_ID, task_id=task.id,
            client_message_id="lease-test", request_hash="a" * 64,
            expected_preference_revision=0, release_id=None, max_tool_calls=4,
            time_budget_ms=30000, lease_owner="new-owner", lease_seconds=30).run
        run_id = run.id
    rental_chat._fail_workflow(USER_ID, run_id, expected_lease_owner="expired-owner",
        code="WORKFLOW.INTERNAL_ERROR", retryable=True)
    with factory() as session:
        run = session.get(RentalWorkflowRun, run_id)
        assert run.status == "running" and run.lease_owner == "new-owner"
    rental_chat._fail_workflow(USER_ID, run_id, expected_lease_owner="new-owner",
        code="WORKFLOW.INTERNAL_ERROR", retryable=True)
    with factory() as session:
        assert session.get(RentalWorkflowRun, run_id).status == "failed"

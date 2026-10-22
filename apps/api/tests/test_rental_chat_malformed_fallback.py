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

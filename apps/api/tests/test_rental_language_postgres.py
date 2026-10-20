"""Complete NUS API dialogue on an explicitly disposable database only."""

import json
import os
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from test_rental_chat_malformed_fallback import (
    AUDIENCE,
    ISSUER,
    KEY,
    USER_ID,
    _token,
)
from test_rental_chat_malformed_fallback import (
    postgres_engine as existing_postgres_engine,
)
from test_rental_constraint_fidelity_postgres import validate_test_database

from api.config import settings
from api.domain.preferences import PreferencePatch, PreferenceState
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
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowRun,
    UserTask,
)
from api.routes import rental_chat
from api.services import rental_advisor
from api.services.rental_extraction import RentalPatchModelOutput


@pytest.fixture(scope="module")
def postgres_engine():
    validate_test_database(make_url(os.environ["TEST_DATABASE_URL"]), os.environ)
    yield from existing_postgres_engine.__wrapped__()


@pytest.mark.parametrize("mode", ["valid", "wrong_strength", "omitted", "malformed"])
def test_nus_two_turn_api_atomic_recovery_replay_and_ownership(
    postgres_engine, monkeypatch, mode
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
                title="SPEC037 synthetic NUS",
                state={},
                revision=1,
                preference_state=PreferenceState().model_dump(mode="json"),
                preference_revision=0,
                conversation_turn_sequence=0,
            )
        )
    messages = ["我想在NUS找房", "预算1500左右，最好通勤30分钟，租一个房间，租期一年"]
    calls = []

    class Runtime:
        def __init__(self, _release):
            pass

        def generate_structured(self, **kwargs):
            index = len(calls)
            calls.append(kwargs)
            if mode == "malformed":
                raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE)
            proposals = (
                [("destination.school", "NUS", "hard", messages[0])]
                if index == 0
                else [
                    ("budget.max_monthly_sgd", 1500, "soft", "预算1500左右"),
                    (
                        "commute.max_minutes",
                        30,
                        "hard" if mode == "wrong_strength" else "soft",
                        "最好通勤30分钟",
                    ),
                    ("rental_mode", "shared", "hard", "租一个房间"),
                    ("lease.term", "一年", "hard", "租期一年"),
                ]
            )
            if mode == "omitted" and index == 1:
                proposals = proposals[:1]
            output = RentalPatchModelOutput(
                reply="收到",
                patch=PreferencePatch(
                    base_revision=index,
                    operations=[
                        {
                            "op": "set",
                            "field": field,
                            "value": value,
                            "strength": strength,
                            "evidence_text": evidence,
                            "source_message_id": f"nus-{index}",
                        }
                        for field, value, strength, evidence in proposals
                    ],
                ),
            )
            return SimpleNamespace(
                value=output,
                generation=GenerationResult(
                    content="{}", model="test-model", usage=GenerationUsage()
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
    monkeypatch.setattr(rental_chat, "AgentRuntime", Runtime)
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
    for index, message in enumerate(messages):
        request = {
            "task_id": str(task_id),
            "message": message,
            "client_message_id": f"nus-{index}",
            "base_preference_revision": index,
        }
        response = client.post("/api/v1/rental-chat", headers=headers, json=request)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["preference_revision"] == index + 1
        if index == 1:
            fields = {
                item["field"]: item for item in result["preference_state"]["values"]
            }
            assert len(fields) == 5
            assert fields["destination.school"]["value"] == "NUS"
            assert fields["budget.max_monthly_sgd"]["strength"] == "soft"
            assert fields["commute.max_minutes"]["value"] == 30
            assert fields["commute.max_minutes"]["strength"] == "soft"
            assert fields["rental_mode"]["value"] == "shared"
            assert fields["lease.term"]["value"] == "一年"
            # SPEC-038 preserves these five fields but still needs room privacy.
            assert not result["ready"] and result["recommendation"] is not None
            assert result["advisor"]["action"] == "ask"
            assert result["advisor"]["questions"][0]["field"] == "rental.privacy"
            assert result["recommendation"]["confirmed_matches"] == []
            assert result["search_result"]["listings"] == []
            assert not result["preference_state"]["pending_clarifications"]
            assert "我还需要先确认「最长通勤」" not in result["reply"]
        replay = client.post(
            "/api/v1/rental-chat", headers=headers, json=request
        ).json()
        assert replay == {**result, "replayed": True}
        assert len(calls) == index + 1
    assert searches[-1].rental_mode == "shared"
    assert {c.type for c in searches[-1].criteria} >= {
        "lease.term",
        "commute.max_minutes",
    }
    assert (
        next(c for c in searches[-1].criteria if c.type == "commute.max_minutes").kind
        == "SOFT"
    )
    foreign = jwt.decode(_token(), KEY, algorithms=["HS256"], audience=AUDIENCE)
    foreign["sub"] = "another-isolated-user"
    denied = client.post(
        "/api/v1/rental-chat",
        json={**request, "client_message_id": "foreign", "base_preference_revision": 2},
        headers={
            "Authorization": "Bearer " + jwt.encode(foreign, KEY, algorithm="HS256")
        },
    )
    assert denied.status_code == 404
    assert len(calls) == 2
    with factory() as session:
        turns = session.scalars(
            select(RentalPreferenceTurn)
            .where(RentalPreferenceTurn.task_id == task_id)
            .order_by(RentalPreferenceTurn.sequence)
        ).all()
        assert len(turns) == 2
        assert len(turns[0].response_payload["preference_state"]["values"]) == 1
        runs = session.scalars(
            select(RentalWorkflowRun).where(RentalWorkflowRun.task_id == task_id)
        ).all()
        assert len(runs) == 2 and all(run.status == "completed" for run in runs)
        events = session.scalars(
            select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id.in_([run.id for run in runs]),
                RentalWorkflowEvent.event_type == "model.fallback_applied",
            )
        ).all()
        if mode == "wrong_strength":
            issue = events[-1].payload["issues"][0]
            assert issue["field"] == "commute.max_minutes"
            assert (
                issue["expected_strength"] == "soft"
                and issue["actual_strength"] == "hard"
            )
        assert all(
            message not in json.dumps([e.payload for e in events], ensure_ascii=False)
            for message in messages
        )
        assert (
            session.scalar(text("select current_database()")).startswith(
                "acceptance_spec036_tests_"
            )
            or os.getenv("CI") == "true"
        )

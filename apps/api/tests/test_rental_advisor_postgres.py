"""SPEC-038 NUS API dialogue on an explicitly disposable database only."""

import json
import os
from dataclasses import replace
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


@pytest.mark.parametrize("calls_per_turn", [1, 2])
@pytest.mark.parametrize(
    "mode",
    ["valid", "wrong_strength", "omitted", "malformed", "timeout", "provider_fallback"],
)
def test_nus_two_turn_api_atomic_recovery_replay_and_ownership(
    postgres_engine, monkeypatch, mode, calls_per_turn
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
                title="SPEC038 disposable NUS",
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
            index = sum(
                c.get("schema_name") != "rental_advisor_decision" for c in calls
            )
            calls.append(kwargs)
            if kwargs.get("schema_name") == "rental_advisor_decision":
                from api.domain.rental_advisor import AdvisorProposal

                return SimpleNamespace(
                    value=AdvisorProposal(action="ask"),
                    generation=GenerationResult(
                        content="{}",
                        model="test-advisor",
                        usage=GenerationUsage(input_tokens=10),
                    ),
                    fallback_used=False,
                )
            if mode == "timeout":
                raise LLMRuntimeError(LLMErrorCode.TIMEOUT)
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
                fallback_used=mode == "provider_fallback",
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
            served=replace(
                environment_release(),
                policy={
                    **environment_release().policy,
                    "max_calls_per_turn": calls_per_turn,
                },
            ),
            rollout_id=None,
            mode=None,
            shadow=None,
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
        if result["advisor"]["questions"]:
            persisted = result["preference_state"]["consultation"]
            from api.domain.rental_advisor import POLICY_VERSION
            assert persisted["policy_version"] == POLICY_VERSION
            assert persisted["question_history"][-1] == {
                "field": result["advisor"]["questions"][0]["field"],
                "context_signature": result["advisor"]["question_context_signature"],
            }
            assert len(persisted["question_history"]) <= 20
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
            assert not result["ready"] and result["recommendation"] is not None
            assert result["advisor"]["action"] == "ask"
            assert result["advisor"]["questions"][0]["field"] == "rental.privacy"
            assert result["search_result"]["listings"] == []
            assert result["recommendation"]["confirmed_matches"] == []
            assert not result["preference_state"]["pending_clarifications"]
            assert "我还需要先确认「最长通勤」" not in result["reply"]
        calls_before_replay = len(calls)
        replay = client.post(
            "/api/v1/rental-chat", headers=headers, json=request
        ).json()
        assert replay == {**result, "replayed": True}
        assert len(calls) == calls_before_replay
        assert len(calls) <= (index + 1) * calls_per_turn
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
    assert sum(c.get("schema_name") != "rental_advisor_decision" for c in calls) == 2
    assert len(calls) <= 2 * calls_per_turn
    if mode == "valid":
        assert len(calls) == 2 * calls_per_turn
    if mode == "provider_fallback":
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


# Reuse the migrated, explicitly disposable inventory; its test-only monthly
# evidence keeps earlier furnishing/transit assertions meaningful under v4.
from test_rental_constraint_fidelity_postgres import engine as engine  # noqa: PLC0414
from test_rental_constraint_fidelity_postgres import (
    inventory as inventory,  # noqa: PLC0414
)
from test_rental_constraint_fidelity_postgres import search

from api.domain.search import ListingSearchRequest
from api.persistence.models import ListingSource


def test_registered_synthetic_source_cannot_be_enabled_by_client_flags(
    inventory, monkeypatch
):
    from sqlalchemy.orm import Session

    with Session(inventory) as session:
        source = session.scalar(
            select(ListingSource.id).where(ListingSource.name == "SPEC036 synthetic")
        )
    monkeypatch.setattr(settings, "ADVISOR_EXCLUDED_SOURCE_IDS", str(source))
    assert (
        search(inventory, ListingSearchRequest(advisor_policy=True, limit=100)).total
        == 0
    )
    assert search(inventory, ListingSearchRequest(limit=100)).total == 0
    with Session(inventory) as session:
        from api.persistence.models import Listing

        assert (
            len(
                session.scalars(
                    select(Listing).where(Listing.source_id == source)
                ).all()
            )
            == 60
        )


def test_quality_screening_uses_observation_evidence_and_preserves_known_failures(
    engine, monkeypatch
):
    from datetime import UTC, datetime
    from decimal import Decimal

    from sqlalchemy.orm import Session

    from api.domain.screening import ScreeningCriterion
    from api.persistence.models import Listing, ListingObservation, Property, Unit
    from api.services.search import search_listings

    monkeypatch.setattr(settings, "ADVISOR_EXCLUDED_SOURCE_IDS", "")
    source = uuid4()
    ids = {}
    cases = [
        ("private", "独立普通房", "月租1500，租期一年", 1500),
        ("bedspace", "男床位", "月租500，租期一年", 500),
        ("shared", "搭房", "月租500，租期一年", 500),
        ("unknown", "房间出租", "月租1300，租期一年", 1300),
        ("night", "主人房日租", "过夜60，两小时30，24小时80", 60),
        ("short", "独立普通房", "月租1300，仅限短租", 1300),
        ("flexible", "独立普通房", "月租1400，长短租均可", 1400),
        ("over", "独立普通房", "月租1700，租期一年", 1700),
    ]
    with Session(engine) as session, session.begin():
        session.add(
            ListingSource(
                id=source, source_type="manual", name="SPEC038 quality disposable"
            )
        )
        for name, title, description, rent in cases:
            listing_id = uuid4()
            ids[name] = listing_id
            session.add(
                Listing(
                    id=listing_id,
                    source_id=source,
                    external_listing_id=name,
                    listing_type="room",
                    status="active",
                    publication_status="published",
                    published_at=datetime.now(UTC),
                    unit=Unit(
                        property=Property(
                            name="SPEC038 disposable",
                            address="Clementi",
                            property_type="hdb_block",
                        )
                    ),
                    observations=[
                        ListingObservation(
                            observed_at=datetime.now(UTC),
                            title=title,
                            description=description,
                            asking_rent=Decimal(rent),
                            currency="SGD",
                            normalization_rule_set_version="spec-002-v1",
                            source_provenance="approved",
                            normalization_metadata={"fields": {}},
                        )
                    ],
                )
            )
    criteria = tuple(
        ScreeningCriterion(criterion_id=field, kind="HARD", type=field, target=value)
        for field, value in [
            ("maximum_monthly_rent_sgd", 1500),
            ("rental.privacy", "private_room"),
            ("lease.term", "一年"),
        ]
    )
    with Session(engine) as session:
        result = search_listings(
            session,
            ListingSearchRequest(
                advisor_policy=True, rental_mode="shared", criteria=criteria, limit=100
            ),
        )
    rows = {
        name: next((r for r in result.listings if r.listing_id == i), None)
        for name, i in ids.items()
    }
    for name in ["bedspace", "shared", "short", "over"]:
        assert rows[name] is None
    for name in ["private", "flexible"]:
        assert rows[name].eligibility == "eligible"
    for name in ["unknown", "night"]:
        assert rows[name].eligibility == "needs_confirmation"
    assert rows["night"].monthly_rent_sgd is None
    assert rows["night"].field_statuses["monthly_rent_sgd"] == "AMBIGUOUS"
    assert rows["night"].advisor_evidence.monthly_status == "conflict"
    # A soft budget is a labeled alternative, never an automatic 10% increase.
    soft = (
        criteria[0].model_copy(update={"kind": criteria[0].kind.__class__.SOFT}),
        *criteria[1:],
    )
    with Session(engine) as session:
        result = search_listings(
            session,
            ListingSearchRequest(
                advisor_policy=True,
                rental_mode="shared",
                criteria=soft,
                limit=100,
                priority="price",
            ),
        )
    over = next(r for r in result.listings if r.listing_id == ids["over"])
    assert over.advisor_group == "alternative" and over.monthly_rent_sgd == 1700
    assert result.listings[0].listing_id == ids["flexible"]

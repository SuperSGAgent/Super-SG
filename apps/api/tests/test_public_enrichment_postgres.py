"""Actual disposable PostgreSQL; providers below are explicit NOT_LIVE fixtures."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from test_advisor_routes_postgres import engine as route_engine
from test_geo_poi_postgres import payload

from api.config import settings
from api.domain.normalization import NormalizeListingRequest, RawListingFields, RawRent
from api.enrichment.domain import AddressResolution, ManualGeoCorrection
from api.enrichment.providers import (
    AddressProviderAuthenticationError,
    AddressProviderRateLimitError,
)
from api.persistence.models import AdvisorEnrichmentOutbox as Job
from api.persistence.models import (
    Listing,
    ListingAmenitySummary,
    ListingObservation,
    ListingSource,
    Property,
    PropertyGeoFact,
    RouteProviderHealth,
    Unit,
)
from api.services.enrichment import EnrichmentService
from api.services.normalization import normalize_single_listing
from api.services.public_enrichment import (
    claim,
    enqueue_listing,
    public_health,
    reserve_search,
    run_public_once,
)


@pytest.fixture(scope="module")
def engine():
    for db in route_engine.__wrapped__():
        script = ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
        with db.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            script.get_revision("20261020_0040").module.upgrade()
        yield db


def add_listing(session):
    stamp = datetime.now(UTC)
    prop = Property(
        name="SPEC050 fixture",
        address="1 Fixture Road Singapore 123456",
        postal_code="123456",
    )
    listing = Listing(
        unit=Unit(property=prop),
        source=ListingSource(source_type="partner_feed", name="SPEC050 NOT_REAL"),
        listing_type="room",
        status="active",
        publication_status="published",
        published_at=stamp,
        observations=[
            ListingObservation(
                observed_at=stamp,
                title="SPEC050 NOT_REAL",
                asking_rent=1200,
                currency="SGD",
                source_provenance="approved",
                normalization_rule_set_version="spec-002-v1",
                normalization_metadata={"fields": {}},
            )
        ],
    )
    session.add(listing)
    session.flush()
    return SimpleNamespace(
        listing_id=listing.id, property_id=prop.id, source_id=listing.source_id
    )


@pytest.fixture
def case(engine, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_ENRICHMENT_ENABLED", True)
    monkeypatch.setattr(settings, "ENRICHMENT_WORKER_ID", "test-public-worker")
    monkeypatch.setattr(settings, "ONEMAP_SEARCH_TOKEN", "test-only-not-network")
    monkeypatch.setattr(settings, "ONEMAP_ROUTE_TOKEN", "")
    monkeypatch.setattr(settings, "ENRICHMENT_DAY_CALL_BUDGET", 100)
    monkeypatch.setattr(settings, "ENRICHMENT_MONTH_CALL_BUDGET", 1000)
    with Session(engine) as session, session.begin():
        session.execute(
            update(Job)
            .where(Job.kind.in_(("geo", "poi")), Job.status.in_(("queued", "running")))
            .values(status="stale")
        )
        session.execute(
            update(Listing)
            .where(
                Listing.source_id.in_(
                    select(ListingSource.id).where(
                        ListingSource.name.in_(
                            ("SPEC050 NOT_REAL", "SPEC049 synthetic")
                        )
                    )
                )
            )
            .values(status="unavailable")
        )
        health = session.get(RouteProviderHealth, "onemap-search")
        if health:
            health.call_budget_state = {}
            health.consecutive_failures = 0
            health.circuit_open_until = None
        value = add_listing(session)
        value.engine = engine
    return value


class FixtureProvider:
    def __init__(self, callback=None, error=None, ambiguous=False):
        self.calls = 0
        self.callback = callback
        self.error = error
        self.ambiguous = ambiguous

    def resolve(self, query):
        self.calls += 1
        if self.callback:
            self.callback()
        if self.error:
            raise self.error
        if self.ambiguous:
            return AddressResolution(
                query_text=query,
                precision="unresolved",
                ambiguous=True,
                provider_version="common-elastic-v2",
            )
        return AddressResolution(
            query_text=query,
            standardized_address="1 Fixture Road Singapore 123456",
            postal_code="123456",
            latitude=1.3,
            longitude=103.8,
            precision="postal",
            confidence=1,
            ambiguous=False,
            provider_version="common-elastic-v2",
        )


def enqueue_case(case):
    with Session(case.engine) as session, session.begin():
        return enqueue_listing(session, case.listing_id).id


def run(case, provider, limit=1):
    for _ in range(limit):
        if not run_public_once(
            bind=case.engine, provider=provider, worker_id="test-public-worker"
        ):
            break


def test_approved_normalization_event_is_atomic_and_replay_idempotent(case):
    request = NormalizeListingRequest(
        source_id=case.source_id,
        source_provenance="approved",
        existing_listing_id=case.listing_id,
        existing_property_id=case.property_id,
        observed_at=datetime.now(UTC) + timedelta(seconds=1),
        fields=RawListingFields(
            property_address="1 Fixture Road Singapore 123456",
            monthly_rent_sgd=RawRent(amount=1200, currency="SGD", period="monthly"),
            title="SPEC050 NOT_REAL",
        ),
    )
    with pytest.raises(RuntimeError), Session(case.engine) as session, session.begin():
        normalize_single_listing(session, request)
        assert (
            session.scalar(
                select(func.count())
                .select_from(Job)
                .where(Job.listing_id == case.listing_id)
            )
            == 1
        )
        raise RuntimeError("rollback approved event")
    with Session(case.engine) as session, session.begin():
        assert (
            session.scalar(
                select(func.count())
                .select_from(Job)
                .where(Job.listing_id == case.listing_id)
            )
            == 0
        )
        normalize_single_listing(session, request)
        first = enqueue_listing(session, case.listing_id)
        again = enqueue_listing(session, case.listing_id)
        assert (
            first.id == again.id
            and first.payload["context"]["source_event"] == "listing.approved"
        )


def test_geo_completion_enqueues_poi_and_preserves_unknown_coverage(case):
    with Session(case.engine) as session, session.begin():
        EnrichmentService(session).sync_snapshot(payload())
    job_id = enqueue_case(case)
    provider = FixtureProvider()
    run(case, provider, 3)
    with Session(case.engine) as session:
        assert session.get(Job, job_id).status == "succeeded" and provider.calls == 1
        summary = session.scalar(
            select(ListingAmenitySummary).where(
                ListingAmenitySummary.listing_id == case.listing_id
            )
        )
        assert (
            summary
            and summary.counts["hawker"] == 1
            and len(summary.unknown_categories) == 4
        )
        assert not summary.stale and summary.walking_distance_status == "not_calculated"
        assert len(session.get(Job, job_id).payload["attempt_history"]) == 1


def test_ambiguous_geo_never_recursively_enqueues_more_geo_jobs(case):
    job_id = enqueue_case(case)
    provider = FixtureProvider(ambiguous=True)
    run(case, provider, 5)
    with Session(case.engine) as session:
        assert provider.calls == 1 and session.get(Job, job_id).status == "failed"
        assert (
            session.scalar(
                select(func.count())
                .select_from(Job)
                .where(Job.listing_id == case.listing_id)
            )
            == 1
        )
        assert session.get(Property, case.property_id).latitude is None


def test_source_query_change_in_flight_drops_result_without_geo_append(case):
    job_id = enqueue_case(case)

    def change():
        with Session(case.engine) as session, session.begin():
            session.get(Property, case.property_id).address = "Changed source address"

    provider = FixtureProvider(callback=change)
    run(case, provider)
    with Session(case.engine) as session:
        assert session.get(Job, job_id).status == "stale"
        assert (
            session.scalar(
                select(func.count())
                .select_from(PropertyGeoFact)
                .where(PropertyGeoFact.property_id == case.property_id)
            )
            == 0
        )


def test_manual_geo_in_flight_cannot_be_overwritten(case):
    job_id = enqueue_case(case)

    def correct():
        with Session(case.engine) as session, session.begin():
            EnrichmentService(session).correct_property(
                case.property_id,
                ManualGeoCorrection(
                    standardized_address="1 Fixture Road Singapore 123456",
                    postal_code="123456",
                    latitude=1.31,
                    longitude=103.81,
                    reason="SPEC050 synthetic manual correction",
                ),
                actor="test-admin",
            )

    run(case, FixtureProvider(callback=correct))
    with Session(case.engine) as session:
        assert session.get(Job, job_id).status == "stale"
        geo = session.scalar(
            select(PropertyGeoFact).where(
                PropertyGeoFact.property_id == case.property_id,
                PropertyGeoFact.is_current.is_(True),
            )
        )
        assert geo.provider == "manual" and float(geo.latitude) == 1.31


def test_429_retries_three_attempts_then_dead_letter_no_fabricated_coordinate(case):
    job_id = enqueue_case(case)
    provider = FixtureProvider(error=AddressProviderRateLimitError())
    for _ in range(3):
        run(case, provider)
        with Session(case.engine) as session, session.begin():
            session.get(Job, job_id).available_at = datetime.now(UTC) - timedelta(
                seconds=1
            )
    with Session(case.engine) as session:
        row = session.get(Job, job_id)
        assert row.status == "failed" and row.attempts == 3 and provider.calls == 3
        assert all(a["status"] == "failed" for a in row.payload["attempt_history"])
        assert session.get(Property, case.property_id).latitude is None


def test_auth_failure_opens_circuit_and_next_job_makes_no_request(case):
    first = enqueue_case(case)
    provider = FixtureProvider(error=AddressProviderAuthenticationError())
    run(case, provider)
    with Session(case.engine) as session, session.begin():
        other = add_listing(session)
        second = enqueue_listing(session, other.listing_id).id
    run(case, provider)
    with Session(case.engine) as session:
        assert provider.calls == 1 and session.get(Job, first).status == "failed"
        assert (
            session.get(Job, second).last_error_code == "ENRICHMENT.SEARCH_CIRCUIT_OPEN"
        )


@pytest.mark.parametrize(
    "limit", ["ENRICHMENT_DAY_CALL_BUDGET", "ENRICHMENT_MONTH_CALL_BUDGET"]
)
def test_public_call_budgets_prevent_network_io(case, monkeypatch, limit):
    monkeypatch.setattr(settings, limit, 0)
    job_id = enqueue_case(case)
    provider = FixtureProvider()
    run(case, provider)
    with Session(case.engine) as session:
        assert (
            provider.calls == 0
            and session.get(Job, job_id).last_error_code
            == "ENRICHMENT.SEARCH_BUDGET_EXHAUSTED"
        )
        assert not session.get(Job, job_id).payload["attempt_history"]


def test_missing_key_and_kill_switch_are_honest_no_io(case, monkeypatch):
    job_id = enqueue_case(case)
    provider = FixtureProvider()
    monkeypatch.setattr(settings, "PUBLIC_ENRICHMENT_ENABLED", False)
    run(case, provider)
    with Session(case.engine) as session:
        assert session.get(Job, job_id).status == "queued"
    monkeypatch.setattr(settings, "PUBLIC_ENRICHMENT_ENABLED", True)
    monkeypatch.setattr(settings, "ONEMAP_SEARCH_TOKEN", "")
    run(case, provider)
    with Session(case.engine) as session:
        assert (
            session.get(Job, job_id).last_error_code
            == "ENRICHMENT.SEARCH_NOT_CONFIGURED"
            and provider.calls == 0
        )


def test_unapproved_draft_cannot_create_public_event(case):
    with Session(case.engine) as session, session.begin():
        original = session.get(Listing, case.listing_id)
        unreviewed = Listing(
            unit_id=original.unit_id,
            source_id=original.source_id,
            status="active",
            publication_status="draft",
            listing_type="room",
        )
        session.add(unreviewed)
        session.flush()
        assert enqueue_listing(session, unreviewed.id) is None


def test_scope_constraint_and_worker_identity_separate_private_and_public(case):
    enqueue_case(case)
    with (
        Session(case.engine) as session,
        session.begin(),
        pytest.raises(PermissionError),
    ):
        claim(session, "route-worker")
    with (
        pytest.raises(IntegrityError),
        Session(case.engine) as session,
        session.begin(),
    ):
        session.add(
            Job(
                kind="geo",
                listing_id=case.listing_id,
                property_id=None,
                identity_key=uuid4().hex * 2,
                payload={},
                status="queued",
                attempts=0,
                available_at=datetime.now(UTC),
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            )
        )


def test_reclaimed_lease_rejects_late_worker_result(case):
    job_id = enqueue_case(case)

    def reclaim():
        with Session(case.engine) as session, session.begin():
            job = session.get(Job, job_id)
            job.lease_owner = "test-public-worker:new"
            job.attempts = 2
            job.lease_expires_at = datetime.now(UTC) + timedelta(seconds=30)

    run(case, FixtureProvider(callback=reclaim))
    with Session(case.engine) as session:
        assert session.get(Job, job_id).status == "running" and session.get(
            Job, job_id
        ).lease_owner.endswith(":new")
        assert (
            session.scalar(
                select(func.count())
                .select_from(PropertyGeoFact)
                .where(PropertyGeoFact.property_id == case.property_id)
            )
            == 0
        )


def test_aggregate_health_contains_no_private_identity_or_query(case):
    enqueue_case(case)
    run(case, FixtureProvider())
    with Session(case.engine) as session:
        health = public_health(session).model_dump_json()
        assert (
            "destination" not in health
            and str(case.property_id) not in health
            and "123456" not in health
        )
        assert public_health(session).actual_search_attempts >= 1


def test_fresh_current_geo_reuse_requires_no_remote_search(case):
    with Session(case.engine) as session, session.begin():
        EnrichmentService(session).sync_snapshot(payload())
        EnrichmentService(session).correct_property(
            case.property_id,
            ManualGeoCorrection(
                standardized_address="1 Fixture Road Singapore 123456",
                postal_code="123456",
                latitude=1.3,
                longitude=103.8,
                reason="SPEC050 fixture precise source",
            ),
            actor="test-admin",
        )
        job = enqueue_listing(session, case.listing_id)
        job_id = job.id
        assert job.kind == "poi" and job.payload["cache_hit"]
    provider = FixtureProvider()
    run(case, provider, 4)
    with Session(case.engine) as session:
        assert provider.calls == 0 and session.get(Job, job_id).status == "succeeded"


def test_new_official_snapshot_enqueues_new_version_summary_without_geo_io(case):
    enqueue_case(case)
    provider = FixtureProvider()
    with Session(case.engine) as session, session.begin():
        EnrichmentService(session).sync_snapshot(payload())
    run(case, provider, 3)
    with Session(case.engine) as session, session.begin():
        snapshot = EnrichmentService(session).sync_snapshot(
            payload(name="New official fixture")
        )
        version = snapshot.snapshot_version
        assert session.scalar(
            select(ListingAmenitySummary).where(
                ListingAmenitySummary.listing_id == case.listing_id
            )
        ).stale
    run(case, provider, 3)
    with Session(case.engine) as session:
        summary = session.scalar(
            select(ListingAmenitySummary).where(
                ListingAmenitySummary.listing_id == case.listing_id
            )
        )
        assert (
            summary.place_snapshot_versions["hawker"] == version
            and not summary.stale
            and provider.calls == 1
        )


def test_global_two_public_reservations_reject_third_without_consuming_budget(case):
    from api.services.public_enrichment import PublicEnrichmentUnavailable

    enqueue_case(case)
    with Session(case.engine) as session, session.begin():
        for _ in range(2):
            other = add_listing(session)
            enqueue_listing(session, other.listing_id)
    for suffix in ("one", "two"):
        with Session(case.engine) as session, session.begin():
            job_id = claim(session, "test-public-worker:" + suffix)
            reserve_search(session, session.get(Job, job_id))
    with (
        pytest.raises(PublicEnrichmentUnavailable),
        Session(case.engine) as session,
        session.begin(),
    ):
        job_id = claim(session, "test-public-worker:three")
        reserve_search(session, session.get(Job, job_id))
    with Session(case.engine) as session:
        assert (
            session.get(RouteProviderHealth, "onemap-search").call_budget_state[
                "day_count"
            ]
            == 2
        )
        assert public_health(session).reserved_search_attempts >= 2


def test_public_worker_does_not_consume_private_route_jobs(case, monkeypatch):
    from test_advisor_routes_postgres import case as route_case
    from test_advisor_routes_postgres import start

    monkeypatch.setattr(settings, "PUBLIC_ENRICHMENT_ENABLED", False)
    private = route_case.__wrapped__(case.engine, monkeypatch)
    start(private)
    monkeypatch.setattr(settings, "PUBLIC_ENRICHMENT_ENABLED", True)
    enqueue_case(case)
    provider = FixtureProvider()
    run(case, provider)
    with Session(case.engine) as session:
        private_jobs = list(session.scalars(select(Job).where(Job.kind == "route")))
        assert private_jobs and all(row.status == "queued" for row in private_jobs)
        assert provider.calls == 1


def test_expired_third_lease_retires_to_dead_letter_without_io(case):
    job_id = enqueue_case(case)
    with Session(case.engine) as session, session.begin():
        job = session.get(Job, job_id)
        job.status = "running"
        job.attempts = 3
        job.lease_owner = "test-public-worker:dead"
        job.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    provider = FixtureProvider()
    run(case, provider)
    with Session(case.engine) as session:
        assert session.get(Job, job_id).status == "failed" and provider.calls == 0


def test_failed_official_snapshot_retains_last_summary_as_stale_not_zero(case):
    with Session(case.engine) as session, session.begin():
        EnrichmentService(session).sync_snapshot(payload())
    enqueue_case(case)
    provider = FixtureProvider()
    run(case, provider, 3)
    with Session(case.engine) as session, session.begin():
        EnrichmentService(session).sync_snapshot(payload(status="failed"))
        job_id = enqueue_listing(session, case.listing_id).id
    run(case, provider, 2)
    with Session(case.engine) as session:
        summary = session.scalar(
            select(ListingAmenitySummary).where(
                ListingAmenitySummary.listing_id == case.listing_id
            )
        )
        assert summary.stale and summary.counts["hawker"] == 1
        assert session.get(Job, job_id).status == "failed" and provider.calls == 1


@pytest.mark.parametrize("model_fails", [True, False])
def test_preview_command_api_preserves_facts_when_model_proposal_fails(
    case, monkeypatch, model_fails
):
    from dataclasses import replace

    from fastapi.testclient import TestClient
    from rental_chat_test_support import (
        AUDIENCE,
        ISSUER,
        KEY,
        USER_ID,
        _token,
    )
    from sqlalchemy.orm import sessionmaker
    from test_rental_constraint_fidelity import preference

    from api.domain.preferences import PreferenceState
    from api.llm.contracts import LLMErrorCode, LLMRuntimeError
    from api.llm.releases import environment_release
    from api.main import app
    from api.persistence.models import UserTask
    from api.routes import rental_chat

    factory = sessionmaker(bind=case.engine, expire_on_commit=False)
    task_id = uuid4()
    state = PreferenceState(
        revision=1, values=(preference("destination.school", "NUS", "soft"),)
    )
    with factory.begin() as session:
        session.add(
            UserTask(
                id=task_id,
                user_id=USER_ID,
                task_type="find_home",
                status="active",
                title="SPEC050 NOT_REAL preview control",
                state={},
                revision=1,
                preference_state=state.model_dump(mode="json"),
                preference_revision=1,
                conversation_turn_sequence=0,
            )
        )
    for key, value in {
        "JWT_TRUSTED_ISSUER": ISSUER,
        "JWT_TRUSTED_AUDIENCE": AUDIENCE,
        "JWT_SIGNATURE_ALGORITHM": "HS256",
        "JWT_VERIFICATION_KEY": KEY,
    }.items():
        monkeypatch.setattr(settings, key, value)

    class FailingRuntime:
        def __init__(self, *args):
            self.calls=0
        def generate_structured(self, **kwargs):
            from api.domain.conversation_agent import AgentStep
            from api.llm.contracts import GenerationResult, GenerationUsage
            if model_fails:raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE)
            self.calls+=1
            step=({'action':'tools','calls':[{'tool':'listings.search'}]}
                  if self.calls==1 and kwargs.get('schema_name')!='rental_agent_answer_review' else {'action':'answer','reply':'先比较初步候选，尚未确认适合。'})
            return SimpleNamespace(value=AgentStep.model_validate(step),generation=GenerationResult(content='{}',model='test-control',usage=GenerationUsage()),fallback_used=False)

    monkeypatch.setattr(rental_chat, "SessionFactory", factory)
    monkeypatch.setattr(rental_chat, "AgentRuntime", FailingRuntime)
    monkeypatch.setattr(
        rental_chat,
        "resolve_agent_release_plan",
        lambda *_a, **_k: SimpleNamespace(
            served=replace(
                environment_release(),
                policy={**environment_release().policy, "max_calls_per_turn": 1},
            ),
            rollout_id=None,
            mode=None,
            shadow=None,
        ),
    )
    response = TestClient(app).post(
        "/api/v1/rental-chat",
        headers={"Authorization": "Bearer " + _token()},
        json={
            "task_id": str(task_id),
            "client_message_id": "preview-control",
            "base_preference_revision": 1,
            "message": "先看看广告，不限制预算",
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["conversation_agent"]["final_answer_valid"] is (not model_fails)
    if model_fails:
        assert result["extraction_status"]=="unparsed" and "本轮修改尚未保存" in result["reply"]
    else:
        assert result["recommendation"] is not None
    assert [
        (value["field"], value["value"])
        for value in result["preference_state"]["values"]
    ] == [("destination.school", "NUS")]
    assert "暂时未能可靠识别" not in result["reply"]


def test_audited_admin_address_change_retains_geo_history_and_enqueues_new_identity(
    case,
):
    from api.acquisition.repository import AcquisitionRepository

    with Session(case.engine) as session, session.begin():
        original = EnrichmentService(session).correct_property(
            case.property_id,
            ManualGeoCorrection(
                standardized_address="1 Fixture Road Singapore 123456",
                postal_code="123456",
                latitude=1.3,
                longitude=103.8,
                reason="SPEC050 existing evidence retained",
            ),
            actor="test-admin",
        )
        old_fact = original.id
        AcquisitionRepository(session).update_core_listing(
            str(case.listing_id),
            actor="test-admin",
            reason="Source-backed structured address correction",
            changes={
                "address": "2 Different Road Singapore 234567",
                "postal_code": "234567",
            },
        )
        session.expire_all()
        listing = session.get(Listing, case.listing_id)
        assert (
            listing.unit.property.id != case.property_id
            and listing.unit.property.latitude is None
        )
        assert (
            session.get(PropertyGeoFact, old_fact) is not None
            and session.get(Property, case.property_id) is not None
        )
        queued = list(
            session.scalars(
                select(Job).where(
                    Job.listing_id == case.listing_id,
                    Job.kind == "geo",
                    Job.status == "queued",
                )
            )
        )
        assert queued and queued[-1].property_id == listing.unit.property.id

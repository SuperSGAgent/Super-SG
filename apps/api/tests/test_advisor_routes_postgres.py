"""Actual disposable PostgreSQL; normalized fixtures are NOT live provider routes."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from test_owner_listing_postgres import engine as migrated_engine
from test_rental_constraint_fidelity import preference

from api.commute.advisor_domain import AdvisorRouteProgress, AdvisorRouteRequest
from api.commute.domain import Itinerary, RouteResult
from api.config import settings
from api.domain.preferences import PreferenceState
from api.enrichment.domain import ManualGeoCorrection
from api.persistence.models import (
    AdvisorEnrichmentOutbox,
    AdvisorRouteBatch,
    CommuteDestination,
    CommuteRouteCache,
    Listing,
    ListingObservation,
    ListingSource,
    Property,
    RouteProviderCall,
    RouteProviderHealth,
    Unit,
    UserTask,
)
from api.services.advisor_routes import AdvisorRouteService, run_route_outbox_once
from api.services.commutes import CommuteConflictError, CommuteNotFoundError
from api.services.enrichment import EnrichmentService


@pytest.fixture(scope="module")
def engine():
    for db in migrated_engine.__wrapped__():
        script = ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
        with db.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            for revision in ("20261019_0038", "20261020_0039"):
                script.get_revision(revision).module.upgrade()
        yield db


@pytest.fixture
def case(engine, monkeypatch):
    monkeypatch.setattr(settings, "ONEMAP_ROUTE_TOKEN", "unit-test-only-no-network")
    monkeypatch.setattr(settings, "ROUTE_DAY_CALL_BUDGET", 10000)
    monkeypatch.setattr(settings, "ROUTE_MONTH_CALL_BUDGET", 100000)
    monkeypatch.setattr(settings, "ROUTE_PROVIDER_ENABLED", True)
    monkeypatch.setattr(settings, "ROUTE_WORKER_ID", "test-route-worker")
    owner = str(uuid4())
    now = datetime.now(UTC)
    state = PreferenceState(
        revision=1,
        values=(
            preference("budget.max_monthly_sgd", 1800),
            preference("rental_mode", "whole_unit"),
            preference("bedrooms.minimum", 1),
            preference("household.occupants", 1),
            preference("location.area", "Clementi"),
            preference("commute.max_minutes", 30, "soft"),
        ),
    )
    with Session(engine) as session, session.begin():
        session.execute(
            update(AdvisorEnrichmentOutbox)
            .where(AdvisorEnrichmentOutbox.status.in_(("queued", "running")))
            .values(status="stale")
        )
        session.execute(
            update(AdvisorRouteBatch)
            .where(AdvisorRouteBatch.status.in_(("queued", "running")))
            .values(status="stale")
        )
        # Archive only prior fixtures in this module's disposable UUID schema.
        for listing in session.scalars(
            select(Listing)
            .join(ListingSource)
            .where(ListingSource.name == "SPEC049 synthetic")
        ):
            listing.publication_status = "archived"
        for health in session.scalars(select(RouteProviderHealth)):
            health.consecutive_failures = 0
            health.circuit_open_until = None
        source = ListingSource(source_type="manual", name="SPEC049 synthetic")
        session.add(source)
        task = UserTask(
            user_id=owner,
            task_type="find_home",
            title="NOT REAL SPEC049",
            state={},
            preference_revision=1,
            preference_state=state.model_dump(mode="json"),
        )
        session.add(task)
        ids = []
        for index in range(12):
            listing = Listing(
                unit=Unit(
                    property=Property(
                        name="Clementi synthetic",
                        address="Clementi",
                        property_type="hdb_block",
                    )
                ),
                source=source,
                external_listing_id=uuid4().hex,
                listing_type="whole_unit",
                status="active",
                publication_status="published",
                published_at=now - timedelta(seconds=index),
                observations=[
                    ListingObservation(
                        observed_at=now - timedelta(seconds=index),
                        title=f"NOT REAL SPEC049-{index}",
                        description=f"整套月租{9999 if index == 11 else 1500}新币。合成路线测试广告。",
                        currency="SGD",
                        asking_rent=9999 if index == 11 else 1500,
                        bedrooms=1,
                        max_occupants=2,
                        normalization_rule_set_version="spec-002-v1",
                        normalization_metadata={"fields": {}},
                        source_provenance="approved",
                    )
                ],
            )
            session.add(listing)
            session.flush()
            ids.append(listing.id)
            EnrichmentService(session).correct_property(
                listing.unit.property.id,
                ManualGeoCorrection(
                    standardized_address="Clementi audited fixture",
                    latitude=1.3000 + index * 0.0001,
                    longitude=103.8,
                    reason="Explicit synthetic coordinate for deterministic fixture",
                ),
                actor="test-admin",
            )
        session.flush()
        destination = CommuteDestination(
            task_id=task.id,
            user_id=owner,
            kind="workplace",
            revision=1,
            source_preference_revision=1,
            raw_text="Public UAT destination",
            standardized_address="Public UAT anchor",
            latitude=1.31,
            longitude=103.81,
            precision="building",
            ambiguous=False,
            candidates=[],
            provider="onemap",
            provider_version="common-elastic-v2",
            confirmed_by_user=False,
            resolved_at=now,
            expires_at=now + timedelta(days=1),
            purge_after=now + timedelta(days=30),
        )
        session.add(destination)
        session.flush()
        return SimpleNamespace(
            engine=engine,
            owner=owner,
            task_id=task.id,
            destination_id=destination.id,
            ids=ids,
        )


def request(case):
    return AdvisorRouteRequest(
        client_request_id=uuid4(),
        task_id=case.task_id,
        preference_revision=1,
        destination_id=case.destination_id,
        mode="transit",
        time_semantics="depart_at",
        travel_at=datetime.now(UTC) + timedelta(days=1),
    )


def start(case, req=None):
    with Session(case.engine) as session, session.begin():
        return (
            AdvisorRouteService(session)
            .start(user_id=case.owner, request=req or request(case))
            .id
        )


class FixtureProvider:
    name = "onemap"
    version = "routing-v2"

    def __init__(self, callback=None):
        self.calls = 0
        self.callback = callback

    def calculate(self, query):
        self.calls += 1
        if self.callback:
            self.callback()
            self.callback = None
        seconds = 600 if abs(query.origin.latitude - 1.3009) < 0.00001 else 2400
        return RouteResult(
            status="available",
            itineraries=(
                Itinerary(
                    total_seconds=seconds,
                    total_distance_meters=6000,
                    walking_seconds=120,
                    transfers=1,
                ),
            ),
            provider=self.name,
            provider_version=self.version,
            queried_at=datetime.now(UTC),
            evidence={"fixture": "NOT_LIVE_PROVIDER"},
        )


def run(case, provider, limit=12):
    for _ in range(limit):
        if not run_route_outbox_once(
            bind=case.engine, provider=provider, worker_id="test-route-worker"
        ):
            break


def test_internal_top10_before_display3_and_safe_completed_snapshot(case):
    batch_id = start(case)
    provider = FixtureProvider()
    run(case, provider)
    with Session(case.engine) as session:
        batch = session.get(AdvisorRouteBatch, batch_id)
        progress = AdvisorRouteService(session).progress(batch)
        AdvisorRouteProgress.model_validate(progress)
        assert len(batch.pool) == 11 and str(case.ids[11]) not in batch.pool
        assert progress["requested_candidates"] == 10 and provider.calls == 10
        assert progress["status"] == "completed", progress
        snapshot = progress["recommendation"]
        assert snapshot and snapshot["binding"]["route_context_id"] == str(batch_id)
        disclosed = snapshot["search_result"]["listings"]
        assert len(disclosed) <= 3 and {r["listing_id"] for r in disclosed} <= set(
            batch.pool
        )
        assert disclosed[0]["listing_id"] == str(
            case.ids[9]
        )  # Originally outside displayed first3.
        assert (
            session.scalar(
                select(func.count())
                .select_from(RouteProviderCall)
                .where(RouteProviderCall.task_id == case.task_id)
            )
            == 10
        )


def test_route_refresh_keeps_owned_unprojected_requirements(case):
    from api.persistence.models import RentalPreferenceTurn

    with Session(case.engine) as s, s.begin():
        s.add(RentalPreferenceTurn(task_id=case.task_id, client_message_id='raw-layout',
            request_hash='d'*64, sequence=1, base_preference_revision=0,
            resulting_preference_revision=1, user_message='至少四卧三卫',
            assistant_reply='fixture only', patch={}, preference_state={},
            response_payload={}, model='fixture-not-live-provider'))
    batch_id=start(case)
    run(case,FixtureProvider())
    with Session(case.engine) as s:
        batch=s.get(AdvisorRouteBatch,batch_id)
        progress=AdvisorRouteService(s).progress(batch)
        assert progress['status']=='completed'
        decision=progress['recommendation']['advisor']
        assert decision['action']!='recommend'
        assert '三卫' in decision['summary']
        assert '未自动筛选' in decision['summary']


def test_exact_request_replay_and_context_cache_hits_are_not_billed_twice(case):
    req = request(case)
    batch_id = start(case, req)
    assert start(case, req) == batch_id
    provider = FixtureProvider()
    run(case, provider)
    assert provider.calls == 10
    again = req.model_copy(update={"client_request_id": uuid4()})
    second = start(case, again)
    run(case, provider)
    with Session(case.engine) as session:
        assert session.get(AdvisorRouteBatch, second).status == "completed"
        assert provider.calls == 10
        assert all(
            row.payload.get("cache_hit")
            for row in session.scalars(
                select(AdvisorEnrichmentOutbox).where(
                    AdvisorEnrichmentOutbox.batch_id == second
                )
            )
        )


def test_owner_isolation_and_missing_provider_degradation(case, monkeypatch):
    batch = start(case)
    with Session(case.engine) as session, pytest.raises(CommuteNotFoundError):
        AdvisorRouteService(session).owned(user_id=str(uuid4()), batch_id=batch)
    monkeypatch.setattr(settings, "ONEMAP_ROUTE_TOKEN", "")
    failed = start(case)
    with Session(case.engine) as session:
        row = session.get(AdvisorRouteBatch, failed)
        assert (
            row.status == "failed"
            and row.failure_code == "ROUTE.PROVIDER_NOT_CONFIGURED"
        )
        assert not session.scalar(
            select(func.count())
            .select_from(RouteProviderCall)
            .where(RouteProviderCall.task_id == case.task_id)
        )


def test_preference_change_in_flight_rejects_cache_and_snapshot(case):
    batch = start(case)

    def change():
        with Session(case.engine) as session, session.begin():
            task = session.get(UserTask, case.task_id)
            task.preference_revision = 2

    provider = FixtureProvider(callback=change)
    run(case, provider, 1)
    with Session(case.engine) as session:
        row = session.get(AdvisorRouteBatch, batch)
        assert row.status == "stale" and row.snapshot_id is None
        assert (
            session.scalar(
                select(func.count())
                .select_from(CommuteRouteCache)
                .where(CommuteRouteCache.task_id == case.task_id)
            )
            == 0
        )


def test_no_client_candidate_override_and_id_reuse_conflicts(case):
    from pydantic import ValidationError

    req = request(case)
    with pytest.raises(ValidationError):
        AdvisorRouteRequest.model_validate(
            req.model_dump() | {"listing_ids": [str(case.ids[11])]}
        )
    start(case, req)
    with (
        Session(case.engine) as session,
        session.begin(),
        pytest.raises(CommuteConflictError),
    ):
        AdvisorRouteService(session).start(
            user_id=case.owner,
            request=AdvisorRouteRequest.model_validate(
                req.model_dump() | {"mode": "walk"}
            ),
        )


def test_slow_previous_time_cannot_replace_newer_query(case):
    original = request(case)
    old = start(case, original)
    new_ids = []

    def replace_query():
        new_ids.append(
            start(
                case,
                original.model_copy(
                    update={
                        "client_request_id": uuid4(),
                        "travel_at": original.travel_at + timedelta(hours=1),
                    }
                ),
            )
        )

    provider = FixtureProvider(callback=replace_query)
    run(case, provider, 12)
    with Session(case.engine) as session:
        assert session.get(AdvisorRouteBatch, old).status == "stale"
        latest = session.get(AdvisorRouteBatch, new_ids[0])
        assert latest.status == "completed"
        assert AdvisorRouteService(session).progress(latest)["recommendation"][
            "binding"
        ]["route_context_id"] == str(latest.id)


def test_changed_source_address_cannot_reuse_old_precise_point(case):
    batch = start(case)
    with Session(case.engine) as session, session.begin():
        listing = session.get(Listing, case.ids[0])
        listing.unit.property.address = "A different source address"
    provider = FixtureProvider()
    run(case, provider, 1)
    with Session(case.engine) as session:
        assert (
            session.get(AdvisorRouteBatch, batch).status == "stale"
            and provider.calls == 0
        )


def test_geo_change_in_flight_cannot_write_current_route(case):
    batch = start(case)

    def change_geo():
        with Session(case.engine) as session, session.begin():
            listing = session.get(Listing, case.ids[0])
            EnrichmentService(session).correct_property(
                listing.unit.property.id,
                ManualGeoCorrection(
                    standardized_address="Clementi audited fixture",
                    latitude=1.4,
                    longitude=103.8,
                    reason="Synthetic in-flight geo correction",
                ),
                actor="test-admin",
            )

    provider = FixtureProvider(callback=change_geo)
    run(case, provider, 1)
    with Session(case.engine) as session:
        assert session.get(AdvisorRouteBatch, batch).status == "stale"
        assert (
            session.scalar(
                select(func.count())
                .select_from(CommuteRouteCache)
                .where(CommuteRouteCache.task_id == case.task_id)
            )
            == 0
        )


def test_task_budget_counts_only_actual_provider_attempts(case, monkeypatch):
    monkeypatch.setattr(settings, "ROUTE_TASK_CALL_BUDGET", 1)
    batch = start(case)
    provider = FixtureProvider()
    run(case, provider)
    with Session(case.engine) as session:
        progress = AdvisorRouteService(session).progress(
            session.get(AdvisorRouteBatch, batch)
        )
        assert provider.calls == 1 and progress["failed_candidates"] == 9
        assert (
            session.scalar(
                select(func.count())
                .select_from(RouteProviderCall)
                .where(RouteProviderCall.task_id == case.task_id)
            )
            == 1
        )
        assert all(
            row.status != "unavailable"
            for row in session.scalars(
                select(CommuteRouteCache).where(
                    CommuteRouteCache.task_id == case.task_id
                )
            )
        )


def test_global_day_budget_is_reserved_atomically(case, monkeypatch):
    with Session(case.engine) as session:
        health = session.get(RouteProviderHealth, "onemap")
        before = (
            int((health.call_budget_state or {}).get("day_count", 0)) if health else 0
        )
    monkeypatch.setattr(settings, "ROUTE_DAY_CALL_BUDGET", before + 1)
    start(case)
    provider = FixtureProvider()
    run(case, provider)
    assert provider.calls == 1
    with Session(case.engine) as session:
        assert (
            session.get(RouteProviderHealth, "onemap").call_budget_state["day_count"]
            == before + 1
        )


def test_kill_switch_creates_no_provider_work(case, monkeypatch):
    monkeypatch.setattr(settings, "ROUTE_PROVIDER_ENABLED", False)
    batch = start(case)
    provider = FixtureProvider()
    run(case, provider)
    with Session(case.engine) as session:
        assert (
            session.get(AdvisorRouteBatch, batch).status == "failed"
            and provider.calls == 0
        )


def test_expired_cache_refresh_appends_history_without_unique_conflict(case):
    req = request(case)
    first = start(case, req)
    provider = FixtureProvider()
    run(case, provider)
    with Session(case.engine) as session, session.begin():
        for cache in session.scalars(
            select(CommuteRouteCache).where(CommuteRouteCache.task_id == case.task_id)
        ):
            cache.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    with Session(case.engine) as session:
        assert (
            AdvisorRouteService(session).progress(
                session.get(AdvisorRouteBatch, first)
            )["status"]
            == "stale"
        )
    second = start(case, req.model_copy(update={"client_request_id": uuid4()}))
    run(case, provider)
    with Session(case.engine) as session:
        assert (
            session.get(AdvisorRouteBatch, second).status == "completed"
            and provider.calls == 20
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(CommuteRouteCache)
                .where(CommuteRouteCache.task_id == case.task_id)
            )
            == 20
        )


def test_global_two_concurrent_reservations_reject_third_without_billing(case):
    from test_commute_routes import _query

    from api.services.route_budget import BudgetedRouteProvider, RouteConcurrencyError

    third = FixtureProvider()

    def third_attempt():
        with pytest.raises(RouteConcurrencyError):
            BudgetedRouteProvider(
                third, bind=case.engine, user_id=case.owner, task_id=case.task_id
            ).calculate(_query())

    second = FixtureProvider(callback=third_attempt)

    def second_attempt():
        BudgetedRouteProvider(
            second, bind=case.engine, user_id=case.owner, task_id=case.task_id
        ).calculate(_query())

    first = FixtureProvider(callback=second_attempt)
    BudgetedRouteProvider(
        first, bind=case.engine, user_id=case.owner, task_id=case.task_id
    ).calculate(_query())
    assert first.calls == second.calls == 1 and third.calls == 0
    with Session(case.engine) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(RouteProviderCall)
                .where(RouteProviderCall.task_id == case.task_id)
            )
            == 2
        )


def test_429_retry_dead_letter_never_caches_no_route(case):
    from api.commute.providers import RouteProviderRateLimitError

    class RateLimited(FixtureProvider):
        def calculate(self, query):
            self.calls += 1
            raise RouteProviderRateLimitError

    batch = start(case)
    with Session(case.engine) as session, session.begin():
        rows = session.scalars(
            select(AdvisorEnrichmentOutbox)
            .where(AdvisorEnrichmentOutbox.batch_id == batch)
            .order_by(AdvisorEnrichmentOutbox.available_at)
        ).all()
        first = rows[0].id
        for row in rows[1:]:
            row.status = "stale"
    provider = RateLimited()
    for _ in range(3):
        with Session(case.engine) as session, session.begin():
            session.get(AdvisorEnrichmentOutbox, first).available_at = datetime.now(
                UTC
            ) - timedelta(seconds=1)
        assert run_route_outbox_once(
            bind=case.engine, provider=provider, worker_id="test-route-worker"
        )
    with Session(case.engine) as session:
        item = session.get(AdvisorEnrichmentOutbox, first)
        assert provider.calls == 3 and item.status == "failed" and item.attempts == 3
        assert item.last_error_code == "ROUTE.PROVIDER_RATE_LIMITED"
        assert (
            session.scalar(
                select(func.count())
                .select_from(CommuteRouteCache)
                .where(CommuteRouteCache.task_id == case.task_id)
            )
            == 0
        )


def test_reclaimed_lease_cannot_be_completed_by_late_old_worker(case):
    batch = start(case)
    with Session(case.engine) as session:
        first = session.scalar(
            select(AdvisorEnrichmentOutbox.id)
            .where(AdvisorEnrichmentOutbox.batch_id == batch)
            .order_by(AdvisorEnrichmentOutbox.available_at)
            .limit(1)
        )

    def reclaim():
        with Session(case.engine) as session, session.begin():
            session.get(AdvisorEnrichmentOutbox, first).lease_expires_at = datetime.now(
                UTC
            ) - timedelta(seconds=1)
        with Session(case.engine) as session, session.begin():
            assert (
                AdvisorRouteService(session).claim(
                    worker_id="test-route-worker:reclaimed"
                )
                == first
            )

    provider = FixtureProvider(callback=reclaim)
    run(case, provider, 1)
    with Session(case.engine) as session:
        item = session.get(AdvisorEnrichmentOutbox, first)
        assert (
            item.status == "running"
            and item.lease_owner == "test-route-worker:reclaimed"
        )
        assert session.get(AdvisorRouteBatch, batch).snapshot_id is None
        assert all(
            row.stale
            for row in session.scalars(
                select(CommuteRouteCache).where(
                    CommuteRouteCache.task_id == case.task_id
                )
            )
        )


def test_private_purge_keeps_public_inventory_and_anonymous_budget_counters(case):
    from api.services.commutes import CommuteService

    batch = start(case)
    provider = FixtureProvider()
    run(case, provider)
    with Session(case.engine) as session, session.begin():
        before = dict(session.get(RouteProviderHealth, "onemap").call_budget_state)
        CommuteService(session).purge_private_data(
            now=datetime.now(UTC) + timedelta(days=31)
        )
        assert session.get(AdvisorRouteBatch, batch) is None
        assert (
            len(
                session.scalars(
                    select(Listing.id).where(Listing.id.in_(case.ids))
                ).all()
            )
            == 12
        )
        assert session.get(RouteProviderHealth, "onemap").call_budget_state == before


def test_source_change_before_query_does_not_authorize_old_coordinate(case):
    with Session(case.engine) as session, session.begin():
        session.get(
            Listing, case.ids[0]
        ).unit.property.address = "Clementi different physical source"
    batch = start(case)
    provider = FixtureProvider()
    run(case, provider, 1)
    with Session(case.engine) as session:
        job = session.scalar(
            select(AdvisorEnrichmentOutbox).where(
                AdvisorEnrichmentOutbox.batch_id == batch,
                AdvisorEnrichmentOutbox.listing_id == case.ids[0],
            )
        )
        assert (
            provider.calls == 0
            and job.status == "failed"
            and job.last_error_code == "ROUTE.ORIGIN_UNRESOLVED"
        )


def test_invalid_provider_credential_opens_circuit_after_one_actual_attempt(case):
    from api.commute.providers import RouteProviderAuthenticationError

    class InvalidCredential(FixtureProvider):
        def calculate(self, query):
            self.calls += 1
            raise RouteProviderAuthenticationError

    batch = start(case)
    provider = InvalidCredential()
    run(case, provider)
    with Session(case.engine) as session:
        assert (
            provider.calls == 1
            and session.get(AdvisorRouteBatch, batch).status == "failed"
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(CommuteRouteCache)
                .where(CommuteRouteCache.task_id == case.task_id)
            )
            == 0
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(RouteProviderCall)
                .where(RouteProviderCall.task_id == case.task_id)
            )
            == 1
        )


def test_generic_worker_identity_cannot_claim_private_route_queue(case):
    start(case)
    with (
        Session(case.engine) as session,
        session.begin(),
        pytest.raises(CommuteConflictError),
    ):
        AdvisorRouteService(session).claim(worker_id="generic-workflow-worker")


def test_destination_changed_in_flight_cannot_publish_old_query(case):
    batch = start(case)

    def change_destination():
        with Session(case.engine) as session, session.begin():
            destination = session.get(CommuteDestination, case.destination_id)
            destination.is_current = False

    provider = FixtureProvider(callback=change_destination)
    run(case, provider, 1)
    with Session(case.engine) as session:
        row = session.get(AdvisorRouteBatch, batch)
        assert row.status == "stale" and row.snapshot_id is None
        assert (
            session.scalar(
                select(func.count())
                .select_from(CommuteRouteCache)
                .where(CommuteRouteCache.task_id == case.task_id)
            )
            == 0
        )

"""Source-wide coverage gates against an explicitly disposable PostgreSQL schema."""

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from test_owner_listing_postgres import engine as migrated_engine

from api.acquisition.domain import JobMode, JobParameters, SourceSnapshot, StoredObject
from api.acquisition.repository import AcquisitionRepository
from api.persistence.models import (
    Listing,
    ListingObservation,
    ListingSource,
    Property,
    Unit,
)

BASE = "https://www.shichengzufang.com"
NOW = datetime(2026, 10, 26, tzinfo=UTC)


def validate_test_database(url, environ):
    local = url.port == 55322 and (url.database or "").startswith("acceptance_")
    ci = (
        environ.get("CI") == "true"
        and environ.get("GITHUB_ACTIONS") == "true"
        and url.port == 5432
        and url.database == "postgres"
        and url.username == "postgres"
    )
    if url.host != "127.0.0.1" or not (local or ci):
        raise ValueError("An explicitly disposable acquisition acceptance database is required")


@pytest.fixture(scope="module")
def engine():
    # The reused fixture migrates and asserts a unique current_schema, then drops
    # only that schema. It never falls back to the application's DATABASE_URL.
    validate_test_database(make_url(os.environ["TEST_DATABASE_URL"]), os.environ)
    yield from migrated_engine.__wrapped__()


def new_source(repository):
    return repository.create_source(
        name="Coverage fixture " + uuid4().hex,
        adapter_key="shichengzufang",
        allowed_domain="www.shichengzufang.com",
        configuration={}, enabled=True,
    )["id"]


def saved_job(session, source, *, index, mode, flag, complete=True, version="1.2.0"):
    checkpoint = {"coverage_complete": complete}
    if flag is not None:
        checkpoint["source_coverage_complete"] = flag
    snapshot = SourceSnapshot(
        adapter_version=version, parser_version="shichengzufang-html-v6", start_url=BASE + "/c31",
    )
    parameters = JobParameters(
        request_interval_ms=250, mode=mode,
        **({"published_from": NOW-timedelta(days=2), "published_to": NOW-timedelta(days=1)}
           if mode == JobMode.INCREMENTAL else {}),
    )
    # Insert historical snapshots as historical evidence. create_job deliberately
    # resolves installed versions and cannot manufacture an old saved job.
    return session.execute(text("""
        INSERT INTO acquisition_jobs(source_id,requested_by,status,source_snapshot,
                                     parameters,checkpoint,created_at)
        VALUES(CAST(:source AS uuid),'coverage-fixture','completed',CAST(:snapshot AS jsonb),
               CAST(:parameters AS jsonb),CAST(:checkpoint AS jsonb),:created)
        RETURNING id::text
    """), {
        "source": source, "snapshot": snapshot.model_dump_json(),
        "parameters": parameters.model_dump_json(), "checkpoint": json.dumps(checkpoint),
        "created": NOW + timedelta(minutes=index),
    }).scalar_one()


@pytest.mark.parametrize("flag", [None, False, True], ids=["legacy-missing", "scoped-only", "full-source"])
@pytest.mark.parametrize("complete", [False, True], ids=["incomplete", "complete"])
def test_only_complete_full_source_incremental_evidence_advances_watermark(engine, flag, complete):
    initial = NOW-timedelta(days=3)
    with Session(engine) as session, session.begin():
        repository = AcquisitionRepository(session)
        source = new_source(repository)
        session.execute(text("UPDATE acquisition_sources SET discovery_watermark=:value WHERE id=CAST(:id AS uuid)"),
                        {"value": initial, "id": source})
        job = saved_job(session, source, index=1, mode=JobMode.INCREMENTAL, flag=flag, complete=complete)
        before = session.execute(text("SELECT source_snapshot,checkpoint FROM acquisition_jobs WHERE id=CAST(:id AS uuid)"),
                                 {"id": job}).one()
        repository._advance_source_state(job)
        after = session.execute(text("SELECT source_snapshot,checkpoint FROM acquisition_jobs WHERE id=CAST(:id AS uuid)"),
                                {"id": job}).one()
        assert after == before  # Advancing source state never rewrites historical evidence.
    # Reopen a fresh session: the assertion observes persisted SQL, not an ORM cache.
    with Session(engine) as session:
        row = session.execute(text("""
            SELECT discovery_watermark,last_complete_reconciliation_at
            FROM acquisition_sources WHERE id=CAST(:id AS uuid)
        """), {"id": source}).one()
        assert row.discovery_watermark == (NOW-timedelta(days=1) if complete and flag is True else initial)
        assert row.last_complete_reconciliation_at is None


def observe(repository, *, source, job, identity, published):
    digest = hashlib.sha256(identity.encode()).hexdigest()
    item, _created = repository.accept_revision(
        job_id=job, source_id=source, external_id=identity, source_url=BASE + "/" + identity,
        observed_at=NOW, raw=StoredObject("fixture", digest + ".html", digest, 10, "text/html"),
        parser_version="shichengzufang-html-v6",
        parsed_payload={"title": "Coverage fixture", "address": identity + " Example Road",
                        "source_published_at": published.isoformat()},
        diff={}, media=[], contact_payload=None,
    )
    repository.add_event(job, "item.accepted", {"external_id": identity})
    return item


def core_listing(session):
    source = ListingSource(id=uuid4(), name="Coverage core fixture", source_type="manual")
    session.add(source)
    listing = Listing(
        source_id=source.id, external_listing_id=uuid4().hex,
        unit=Unit(property=Property(name="Coverage target", address="Target Example Road", property_type="hdb_block")),
        listing_type="room", status="active", publication_status="published", published_at=NOW,
        observations=[ListingObservation(
            observed_at=NOW, title="Coverage target", description="Synthetic acceptance evidence",
            asking_rent=1200, currency="SGD", status="active",
            normalization_rule_set_version="spec-002-v1", source_provenance="approved",
            normalization_metadata={"fields": {}},
        )],
    )
    session.add(listing)
    session.flush()
    return str(listing.id)


def target_state(session, item):
    return session.execute(text("""
        SELECT item.consecutive_missing_runs,item.review_reason,
               listing.status,listing.publication_status,
               (SELECT count(*) FROM listing_observations observation
                WHERE observation.listing_id=listing.id) AS observation_count,
               (SELECT count(*) FROM acquisition_revisions revision
                WHERE revision.item_id=item.id) AS revision_count
        FROM acquisition_items item JOIN listings listing ON listing.id=item.core_listing_id
        WHERE item.id=CAST(:item AS uuid)
    """), {"item": item}).mappings().one()


@pytest.mark.parametrize(
    "flags,legacy_version,expected_counts",
    [
        ((True, True, True), False, (1, 2)),
        ((None, None, None), False, (0, 0)),
        ((False, False, False), False, (0, 0)),
        ((None, True, True), False, (0, 1)),
        ((None, True, True), True, (0, 1)),
        ((True, True, None), False, (1, 1)),
        ((True, False, True), False, (0, 1)),
    ],
    ids=["two-full-omissions", "legacy-unproven", "scoped-only", "missing-prior-proof",
         "old-version-prior", "missing-current-proof", "partial-between-full-runs"],
)
def test_two_comparable_full_source_omissions_only_preserve_or_soft_downlist(
    engine, flags, legacy_version, expected_counts,
):
    with Session(engine) as session, session.begin():
        repository = AcquisitionRepository(session)
        source = new_source(repository)
        listing = core_listing(session)
        jobs = [saved_job(session, source, index=index, mode=JobMode.INVENTORY_RECONCILIATION,
                          flag=flag, version="1.1.0" if legacy_version and index == 0 else "1.2.0")
                for index, flag in enumerate(flags)]
        target = observe(repository, source=source, job=jobs[0], identity="target", published=NOW-timedelta(days=2))
        session.execute(text("""
            UPDATE acquisition_items SET review_status='approved',review_reason=NULL,core_listing_id=CAST(:listing AS uuid)
            WHERE id=CAST(:item AS uuid)
        """), {"listing": listing, "item": target})
        initial = dict(target_state(session, target))
        assert initial["consecutive_missing_runs"] == 0
        assert initial["observation_count"] == initial["revision_count"] == 1
        for index, job in enumerate(jobs):
            # Current and prior observed date ranges bracket the omitted target.
            # Two immutable anchor identities keep comparison coverage constant.
            for identity, age in (("lower-anchor", 3), ("upper-anchor", 1)):
                observe(repository, source=source, job=job, identity=identity, published=NOW-timedelta(days=age))
            if index == 0:
                continue
            repository._record_comparable_run_omissions(job)
            repository._advance_source_state(job)
            reconciled_at = session.execute(text("""
                SELECT last_complete_reconciliation_at FROM acquisition_sources
                WHERE id=CAST(:source AS uuid)
            """), {"source": source}).scalar_one()
            assert (reconciled_at is not None) == any(flag is True for flag in flags[1:index+1])
            state = target_state(session, target)
            expected = expected_counts[index-1]
            assert state["consecutive_missing_runs"] == expected
            assert state["review_reason"] == (
                "confirmed_unavailable" if expected >= 2 else "suspected_unavailable" if expected == 1 else None
            )
            assert (state["status"], state["publication_status"]) == (
                ("unavailable", "archived") if expected >= 2 else ("active", "published")
            )
            assert state["observation_count"] == (2 if expected >= 2 else 1)
            assert state["revision_count"] == 1  # Raw evidence and original revision survive downlisting.
        historical = session.execute(text("SELECT source_snapshot,checkpoint FROM acquisition_jobs WHERE id=CAST(:job AS uuid)"),
                                     {"job": jobs[0]}).one()
        assert historical.source_snapshot["adapter_version"] == ("1.1.0" if legacy_version else "1.2.0")
        assert historical.checkpoint.get("source_coverage_complete") == flags[0]
    with Session(engine) as session:
        persisted = target_state(session, target)
        assert persisted["consecutive_missing_runs"] == expected_counts[-1]
        unavailable = session.execute(text("""
            SELECT count(*) FROM listing_observations
            WHERE listing_id=CAST(:listing AS uuid) AND status='unavailable'
        """), {"listing": listing}).scalar_one()
        assert unavailable == int(expected_counts[-1] >= 2)

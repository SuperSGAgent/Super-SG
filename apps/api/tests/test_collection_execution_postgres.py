"""Actual PG source projection, new-job resolution, and immutable history."""

from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.orm import Session
from test_collection_execution import old_snapshot
from test_owner_listing_postgres import engine as migrated_engine

from api.acquisition.domain import JobParameters
from api.acquisition.repository import AcquisitionRepository


@pytest.fixture(scope="module")
def engine():
    yield from migrated_engine.__wrapped__()


def test_stale_source_manual_and_scheduled_jobs_preserve_history(engine):
    with Session(engine) as session, session.begin():
        repo = AcquisitionRepository(session)
        source = repo.create_source(
            name="Version test " + uuid4().hex,
            adapter_key="shichengzufang",
            allowed_domain="www.shichengzufang.com",
            configuration={
                "parserVersion": "shichengzufang-html-v5",
                "adapterVersion": "1.1.0",
                "startUrl": "https://www.shichengzufang.com/",
                "itemLimit": 1,
                "pageLimit": 1,
            },
            enabled=True,
        )
        projected = next(s for s in repo.list_sources() if s["id"] == source["id"])
        assert projected["configuration"]["parserVersion"] == "shichengzufang-html-v6"
        # Projection must not silently rewrite the saved source configuration.
        assert (
            session.execute(
                text(
                    "SELECT configuration->>'parserVersion' FROM acquisition_sources WHERE id=CAST(:id AS uuid)"
                ),
                {"id": source["id"]},
            ).scalar_one()
            == "shichengzufang-html-v5"
        )
        job = repo.create_job(
            source_id=source["id"],
            requested_by="reviewer",
            snapshot=old_snapshot(),
            parameters=JobParameters(request_interval_ms=1000),
        )
        assert job["source_snapshot"]["parser_version"] == "shichengzufang-html-v6"
        assert (
            session.execute(
                text(
                    "SELECT count(*) FROM acquisition_job_events WHERE job_id=CAST(:id AS uuid) AND event_type='job.versions_resolved'"
                ),
                {"id": job["id"]},
            ).scalar_one()
            == 1
        )
        # Model an actual paused pre-upgrade run; leave it and its checkpoint intact.
        session.execute(
            text(
                "UPDATE acquisition_jobs SET status='paused', source_snapshot=CAST(:snapshot AS jsonb), checkpoint=CAST(:checkpoint AS jsonb) WHERE id=CAST(:id AS uuid)"
            ),
            {
                "id": job["id"],
                "snapshot": old_snapshot().model_dump_json(),
                "checkpoint": '{"item_count":8}',
            },
        )
        repo.update_source_schedule(
            source["id"],
            enabled=True,
            incremental_interval_minutes=30,
            reconciliation_interval_hours=24,
        )
        assert repo.enqueue_due_scheduled_jobs() >= 1
        jobs = [j for j in repo.list_jobs() if j["source_id"] == source["id"]]
        assert (
            repo.get_job(job["id"])["source_snapshot"]["parser_version"]
            == "shichengzufang-html-v5"
        )
        assert repo.get_job(job["id"])["checkpoint"] == {"item_count": 8}
        assert all(
            j["source_snapshot"]["parser_version"] == "shichengzufang-html-v6"
            for j in jobs
            if j["id"] != job["id"]
        )
        repo.update_source_schedule(
            source["id"],
            enabled=False,
            incremental_interval_minutes=30,
            reconciliation_interval_hours=24,
        )


def test_restored_hozuko_schedule_never_enqueues(engine):
    with Session(engine) as session, session.begin():
        repo = AcquisitionRepository(session)
        source = repo.create_source(
            name="Manual-only " + uuid4().hex,
            adapter_key="hozuko",
            allowed_domain="www.hozuko.com",
            configuration={},
            enabled=True,
        )
        repo.update_source_schedule(
            source["id"],
            enabled=True,
            incremental_interval_minutes=30,
            reconciliation_interval_hours=24,
        )
        repo.enqueue_due_scheduled_jobs()
        assert not [j for j in repo.list_jobs() if j["source_id"] == source["id"]]


@pytest.mark.parametrize(
    "action,expected", [("pause", "paused"), ("cancel", "cancelled"), (None, "failed")]
)
def test_late_worker_failure_cannot_overwrite_operator_state(engine, action, expected):
    with Session(engine) as session, session.begin():
        repo = AcquisitionRepository(session)
        source = repo.create_source(
            name="Lease test " + uuid4().hex,
            adapter_key="shichengzufang",
            allowed_domain="www.shichengzufang.com",
            configuration={},
            enabled=True,
        )
        job = repo.create_job(
            source_id=source["id"],
            requested_by="fixture",
            snapshot=old_snapshot(),
            parameters=JobParameters(request_interval_ms=1000),
        )
        session.execute(
            text(
                "UPDATE acquisition_jobs SET status='running',lease_owner='old-worker',lease_expires_at=now()+interval '1 minute' WHERE id=CAST(:id AS uuid)"
            ),
            {"id": job["id"]},
        )
        if action:
            assert repo.control_job(job["id"], action)
        assert repo.fail_owned_job(
            job["id"],
            "old-worker",
            "failed",
            code="WORKER.LEASE_EXPIRED",
            detail="late failure",
        ) is (action is None)
        assert repo.get_job(job["id"])["status"] == expected


def test_restored_event_sequence_recovers_and_never_rewinds(engine):
    migration = (
        ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
        .get_revision("20261021_0046")
        .module
    )
    with Session(engine) as session, session.begin():
        repo = AcquisitionRepository(session)
        source = repo.create_source(
            name="Sequence recovery " + uuid4().hex,
            adapter_key="shichengzufang",
            allowed_domain="www.shichengzufang.com",
            configuration={},
            enabled=True,
        )
        job = repo.create_job(
            source_id=source["id"],
            requested_by="fixture",
            snapshot=old_snapshot(),
            parameters=JobParameters(request_interval_ms=1000),
        )
        before = session.execute(
            text("SELECT id,event_type,payload FROM acquisition_job_events ORDER BY id")
        ).all()
        session.execute(
            text(
                "SELECT setval(pg_get_serial_sequence('acquisition_job_events','id'),1,false)"
            )
        )
        with Operations.context(MigrationContext.configure(session.connection())):
            migration.upgrade()
        repo.add_event(job["id"], "fixture.after_recovery", {})
        after = session.execute(
            text("SELECT id,event_type,payload FROM acquisition_job_events ORDER BY id")
        ).all()
        assert after[:-1] == before
        assert after[-1].id > before[-1].id
        session.execute(
            text(
                "SELECT setval(pg_get_serial_sequence('acquisition_job_events','id'),999999,true)"
            )
        )
        with Operations.context(MigrationContext.configure(session.connection())):
            migration.upgrade()
        repo.add_event(job["id"], "fixture.no_rewind", {})
        assert (
            session.scalar(text("SELECT max(id) FROM acquisition_job_events"))
            == 1000000
        )

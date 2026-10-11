"""Source repair integration tests, only in a disposable acceptance database."""

import json
import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

sys.path.insert(0, str(Path(__file__).parent))
import acquisition


@pytest.fixture
def connection(tmp_path, monkeypatch):
    url = make_url(os.environ["ACCEPTANCE_TEST_DATABASE_URL"])
    assert url.host == "127.0.0.1" and url.port == 55322
    assert url.database.startswith("acceptance_shicheng_tests_")
    engine = create_engine(url)
    monkeypatch.setattr(acquisition, "SHICHENG_BEFORE", tmp_path / "source-before.json")
    monkeypatch.setattr(acquisition, "BACKUP", tmp_path / "acquisition-before.json")
    monkeypatch.setattr(acquisition, "FLAG", tmp_path / "acquisition-enabled.json")
    acquisition.BACKUP.write_text(json.dumps({"baseline": "df5b9f4", "sources": []}))
    acquisition.FLAG.write_text("{}")
    try:
        with engine.connect() as conn, conn.begin() as transaction:
            conn.execute(
                text("""
                CREATE TABLE acquisition_sources (
                    id uuid PRIMARY KEY, name text, adapter_key text,
                    allowed_domain text, configuration jsonb,
                    enabled boolean, schedule_enabled boolean
                )
            """)
            )
            conn.execute(
                text("""
                CREATE TABLE acquisition_jobs (
                    id int PRIMARY KEY, source_id uuid REFERENCES acquisition_sources(id),
                    status text
                )
            """)
            )
            yield conn
            transaction.rollback()
    finally:
        engine.dispose()


def source(connection):
    return dict(
        connection.execute(text("SELECT * FROM acquisition_sources")).mappings().one()
    )


def test_missing_source_repaired_idempotently_without_jobs(connection):
    acquisition.ensure_shicheng_source(connection)
    acquisition.ensure_shicheng_source(connection)
    row = source(connection)
    assert row["adapter_key"] == "shichengzufang"
    assert row["enabled"] and not row["schedule_enabled"]
    assert row["configuration"] == acquisition.SHICHENG_CONFIGURATION
    assert "itemLimit" not in row["configuration"]
    assert "pageLimit" not in row["configuration"]
    assert (
        connection.execute(text("SELECT count(*) FROM acquisition_jobs")).scalar_one()
        == 0
    )
    backup = json.loads(acquisition.BACKUP.read_text())
    assert backup["sources"] == [
        {
            "id": str(row["id"]),
            "adapter_key": "shichengzufang",
            "enabled": False,
            "schedule_enabled": False,
        }
    ]
    journal = json.loads(acquisition.SHICHENG_BEFORE.read_text())
    assert journal["acquisition_backup_before"] == {
        "baseline": "df5b9f4",
        "sources": [],
    }


def test_initial_seed_stays_disabled_until_manual_worker_opt_in(connection):
    acquisition.FLAG.unlink()
    acquisition.ensure_shicheng_source(connection)
    assert source(connection)["enabled"] is False
    acquisition.FLAG.write_text("{}")
    acquisition.ensure_shicheng_source(connection)
    assert source(connection)["enabled"] is True


def test_rollback_retains_history_and_reuses_identity(connection):
    acquisition.ensure_shicheng_source(connection)
    row = source(connection)
    connection.execute(
        text("INSERT INTO acquisition_jobs VALUES (1,:id,'completed')"),
        {"id": row["id"]},
    )
    acquisition.disable_shicheng_source(connection)
    acquisition.disable_shicheng_source(connection)
    assert source(connection)["enabled"] is False
    acquisition.ensure_shicheng_source(connection)
    assert source(connection)["id"] == row["id"]
    assert (
        connection.execute(text("SELECT count(*) FROM acquisition_jobs")).scalar_one()
        == 1
    )


@pytest.mark.parametrize("status", ["queued", "running", "retryable"])
def test_rollback_refuses_active_jobs(connection, status):
    acquisition.ensure_shicheng_source(connection)
    connection.execute(
        text("INSERT INTO acquisition_jobs VALUES (1,:id,:status)"),
        {"id": source(connection)["id"], "status": status},
    )
    with pytest.raises(SystemExit, match="active"):
        acquisition.disable_shicheng_source(connection)
    assert source(connection)["enabled"] is True


@pytest.mark.parametrize(
    "change",
    [
        "schedule_enabled=true",
        "configuration='{}'::jsonb",
        "allowed_domain='example.com'",
        "name='Changed source'",
    ],
)
def test_changed_source_is_not_overwritten(connection, change):
    acquisition.ensure_shicheng_source(connection)
    connection.execute(text("UPDATE acquisition_sources SET " + change))
    before = source(connection)
    with pytest.raises(SystemExit, match="differs"):
        acquisition.ensure_shicheng_source(connection)
    with pytest.raises(SystemExit, match="differs"):
        acquisition.disable_shicheng_source(connection)
    assert source(connection) == before


def test_unknown_existing_source_requires_inspection(connection):
    connection.execute(
        text("""
        INSERT INTO acquisition_sources VALUES
        ('10000000-0000-0000-0000-000000000001','Existing','shichengzufang',
         'www.shichengzufang.com','{}',true,false)
    """)
    )
    with pytest.raises(SystemExit, match="ownership"):
        acquisition.ensure_shicheng_source(connection)
    assert not acquisition.SHICHENG_BEFORE.exists()


def test_transaction_retry_reuses_journal_without_duplicate_backup(connection):
    transaction = connection.begin_nested()
    acquisition.ensure_shicheng_source(connection)
    original_id = source(connection)["id"]
    transaction.rollback()
    acquisition.ensure_shicheng_source(connection)
    assert source(connection)["id"] == original_id
    assert len(json.loads(acquisition.BACKUP.read_text())["sources"]) == 1


def test_changed_rollback_baseline_is_refused(connection):
    acquisition.ensure_shicheng_source(connection)
    backup = json.loads(acquisition.BACKUP.read_text())
    backup["sources"][0]["enabled"] = True
    acquisition.BACKUP.write_text(json.dumps(backup))
    with pytest.raises(SystemExit, match="baseline changed"):
        acquisition.ensure_shicheng_source(connection)

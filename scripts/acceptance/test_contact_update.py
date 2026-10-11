import json
from contextlib import nullcontext

import contact_update as update
import pytest
from sqlalchemy import text
from test_shicheng_source import connection as pg_connection

connection = pg_connection


@pytest.fixture
def runtime(connection, tmp_path, monkeypatch):
    root, repo = tmp_path / "runtime", tmp_path / "repo"
    root.mkdir()
    (root / "backend-env.json").write_text("{}")
    monkeypatch.setattr(update, "ROOT", root)
    monkeypatch.setattr(update, "REPO", repo)
    monkeypatch.setattr(update, "BACKUP", root / "before")
    monkeypatch.setattr(update, "MANIFEST", root / "before/manifest.json")
    journal = root / "source.json"
    journal.write_text(
        json.dumps({"source_id": "10000000-0000-0000-0000-000000000001"})
    )
    monkeypatch.setattr(update, "SHICHENG_BEFORE", journal)
    connection.execute(
        text("""
        INSERT INTO acquisition_sources VALUES
        ('10000000-0000-0000-0000-000000000001','Fixture','shichengzufang',
         'www.shichengzufang.com','{"parserVersion":"shichengzufang-html-v5"}',true,false)
    """)
    )

    class Engine:
        def begin(self):
            return nullcontext(connection)

        def dispose(self):
            pass

    monkeypatch.setattr(update, "create_engine", lambda _: Engine())
    monkeypatch.setattr(update, "configuration", lambda: {"DATABASE_URL": "fixture"})
    calls = []
    monkeypatch.setattr(update, "stop_apps", lambda: calls.append("stop"))
    monkeypatch.setattr(update, "start_apps", lambda: calls.append("start"))
    for target, source in update.targets().items():
        candidate = repo / source
        candidate.parent.mkdir(parents=True, exist_ok=True)
        candidate.write_text("new")
        if "shicheng_contacts.py" not in source:
            original = root / target
            original.parent.mkdir(parents=True, exist_ok=True)
            original.write_text("before")
    return connection, root, repo, calls


def test_apply_rollback_and_retry_preserve_source_flags_data_and_environment(runtime):
    connection, root, _, calls = runtime
    before = {target: update.digest(root / target) for target in update.targets()}
    update.main("apply")
    update.main("apply")
    row = connection.execute(text("SELECT * FROM acquisition_sources")).mappings().one()
    assert row["configuration"]["parserVersion"] == "shichengzufang-html-v6"
    assert row["enabled"] and not row["schedule_enabled"]
    assert connection.scalar(text("SELECT count(*) FROM acquisition_jobs")) == 0
    update.main("rollback")
    assert {
        target: update.digest(root / target) for target in update.targets()
    } == before
    assert (root / "backend-env.json").read_text() == "{}"
    update.main("apply")
    assert calls.count("stop") == 3


@pytest.mark.parametrize("changed", ["runtime", "backup", "config", "source"])
def test_unknown_changes_block_rollback(runtime, changed):
    connection, root, _, calls = runtime
    update.main("apply")
    target = next(iter(update.targets()))
    if changed == "source":
        connection.execute(text("UPDATE acquisition_sources SET enabled=false"))
    else:
        file = (
            root / target
            if changed == "runtime"
            else update.BACKUP / target
            if changed == "backup"
            else root / "backend-env.json"
        )
        file.write_text(file.read_text() + "changed")
    with pytest.raises(SystemExit):
        update.main("rollback")
    assert calls.count("stop") == 1


@pytest.mark.parametrize("status", ["queued", "running", "retryable", "paused"])
def test_active_jobs_block_update_before_any_stop(runtime, status):
    connection, _, _, calls = runtime
    connection.execute(
        text(
            "INSERT INTO acquisition_jobs SELECT 1,id,:status FROM acquisition_sources"
        ),
        {"status": status},
    )
    with pytest.raises(SystemExit, match="Active acceptance jobs"):
        update.main("apply")
    assert calls == []


def test_interrupted_apply_can_resume_from_mixed_hashes(runtime):
    connection, root, _, _ = runtime
    update.main("apply")
    manifest = json.loads(update.MANIFEST.read_text())
    manifest["state"] = "transition"
    update.save(update.MANIFEST, manifest)
    target = next(iter(update.targets()))
    (root / target).write_bytes((update.BACKUP / target).read_bytes())
    connection.execute(
        text(
            "UPDATE acquisition_sources SET configuration='{"
            + '"parserVersion":"shichengzufang-html-v5"'
            + "}'::jsonb"
        )
    )
    update.main("apply")
    assert update.digest(root / target) == manifest["files"][target]["after"]

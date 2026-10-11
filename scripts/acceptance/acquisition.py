"""Opt-in manual acquisition for the retained acceptance stack; never business.

Reuse the existing runner without scheduled enqueueing, workflow jobs or cleanup.
No collection jobs are created by this tool. All credentials remain outside Git.
"""

import hashlib
import json
import os
import subprocess
import sys
import time
from inspect import getfile
from pathlib import Path
from uuid import uuid4

import httpx
from environment import PYTHON, REPO, ROOT, guard, save, start_apps, stop_apps
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

FLAG = ROOT / "acquisition-enabled.json"
BACKUP = ROOT / "acquisition-before.json"
WORKER = "apps/api/src/api/acquisition/worker.py"
RUNTIME = ROOT / "app" / WORKER
ORIGINAL = ROOT / "acquisition-worker-before.py"
ADAPTERS = ("shichengzufang", "rentinsingapore", "hozuko")
SHICHENG_BEFORE = ROOT / "shicheng-source-before.json"
# Existing SPEC-014 configuration, verified against the original successful job.
# No business records, watermarks or jobs are copied into acceptance.
SHICHENG_CONFIGURATION = {
    "startUrl": "https://www.shichengzufang.com/",
    "executorMode": "http",
    "parserVersion": "shichengzufang-html-v5",
    "adapterVersion": "1.1.0",
    "requestIntervalMs": 250,
}
INSTANCE = "acceptance-manual-acquisition"
WEB_FILES = (
    "src/lib/acquisition-api.ts",
    "src/components/admin/acquisition/acquisition-jobs.tsx",
)


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_environment(env, keys):
    url = make_url(env["DATABASE_URL"])
    if (url.host, url.port, url.database) != ("127.0.0.1", 55322, "postgres"):
        raise SystemExit("Refusing a database outside the retained acceptance project")
    expected = {
        "APP_ENV": "test",
        "ACQUISITION_STORAGE_URL": "http://127.0.0.1:55321",
        "ACQUISITION_STAGING_BUCKET": "acquisition-staging",
        "LISTING_MEDIA_BUCKET": "listing-media",
    }
    if any(env.get(key) != value for key, value in expected.items()):
        raise SystemExit("Unexpected acceptance storage or runtime configuration")
    if keys["API_URL"] != expected["ACQUISITION_STORAGE_URL"] or not keys.get(
        "SERVICE_ROLE_KEY"
    ):
        raise SystemExit("Unexpected acceptance credentials")
    if env.get("ACQUISITION_STORAGE_SERVICE_KEY") != keys["SERVICE_ROLE_KEY"]:
        raise SystemExit(
            "Storage credential does not belong to this acceptance project"
        )


def configuration():
    guard()
    env = json.loads((ROOT / "backend-env.json").read_text())
    keys = json.loads((ROOT / "supabase-secrets.json").read_text())
    validate_environment(env, keys)
    return env


def worker_command(env):
    if env != configuration():
        raise SystemExit("Worker environment differs from retained acceptance settings")
    state = json.loads(FLAG.read_text())
    if state["runtime_sha256"] != fingerprint(RUNTIME):
        raise SystemExit("Acceptance worker source changed; inspect before starting")
    if state["environment_sha256"] != fingerprint(ROOT / "backend-env.json"):
        raise SystemExit("Acceptance configuration changed; inspect before starting")
    api = ROOT / "app/apps/api"
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
    ).strip()
    return (
        [str(PYTHON), str(REPO / "scripts/acceptance/acquisition.py"), "worker"],
        api,
        env
        | {
            "PYTHONPATH": str(api / "src"),
            "ACQUISITION_WORKER_ID": INSTANCE,
            "PGAPPNAME": INSTANCE,
            "SUPER_SG_RELEASE_SHA": revision,
        },
    )


def sync_admin_web(*, restore=False):
    changes = []
    for relative in WEB_FILES:
        source = "apps/web/" + relative
        baseline = subprocess.check_output(
            ["git", "show", "df5b9f4:" + source], cwd=REPO
        )
        candidate = (REPO / source).read_bytes()
        target = ROOT / "admin-web" / relative
        if target.read_bytes() not in (baseline, candidate):
            raise SystemExit("Admin frontend changed; inspect before synchronization")
        changes.append((target, baseline if restore else candidate))
    for target, content in changes:
        target.write_bytes(content)


def managed_shicheng(connection, *, create=False):
    """Own exactly one acceptance source; journal before inserting for retries."""
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtext('acceptance-shicheng-source'))")
    )
    rows = list(
        connection.execute(
            text(
                "SELECT id::text,name,allowed_domain,configuration,schedule_enabled "
                "FROM acquisition_sources WHERE adapter_key='shichengzufang' FOR UPDATE"
            )
        ).mappings()
    )
    if not SHICHENG_BEFORE.exists():
        if rows or not create:
            raise SystemExit("Shicheng source has no ownership journal; inspect first")
        save(
            SHICHENG_BEFORE,
            {
                "baseline": "a827cb7",
                "source_id": str(uuid4()),
                "acquisition_backup_before": json.loads(BACKUP.read_text())
                if BACKUP.exists()
                else None,
            },
        )
    source_id = json.loads(SHICHENG_BEFORE.read_text())["source_id"]
    if not rows and create:
        connection.execute(
            text(
                "INSERT INTO acquisition_sources "
                "(id,name,adapter_key,allowed_domain,configuration,enabled,schedule_enabled) "
                "VALUES (CAST(:id AS uuid),'Shichengzufang','shichengzufang',"
                "'www.shichengzufang.com',CAST(:configuration AS jsonb),false,false)"
            ),
            {"id": source_id, "configuration": json.dumps(SHICHENG_CONFIGURATION)},
        )
    elif len(rows) != 1 or dict(rows[0]) != {
        "id": source_id,
        "name": "Shichengzufang",
        "allowed_domain": "www.shichengzufang.com",
        "configuration": SHICHENG_CONFIGURATION,
        "schedule_enabled": False,
    }:
        raise SystemExit("Shicheng source differs from managed configuration")
    return source_id


def ensure_shicheng_source(connection):
    source_id = managed_shicheng(connection, create=True)
    # Extend the existing disable baseline with the new source's disabled state.
    # The unmodified earlier backup remains in the source ownership journal.
    if BACKUP.exists():
        backup = json.loads(BACKUP.read_text())
        expected = {
            "id": source_id,
            "adapter_key": "shichengzufang",
            "enabled": False,
            "schedule_enabled": False,
        }
        existing = [
            r for r in backup["sources"] if r["adapter_key"] == "shichengzufang"
        ]
        if existing and existing != [expected]:
            raise SystemExit("Shicheng rollback baseline changed; inspect first")
        if not existing:
            backup["sources"] = sorted(
                [*backup["sources"], expected], key=lambda r: r["id"]
            )
            save(BACKUP, backup)
    if FLAG.exists():
        connection.execute(
            text(
                "UPDATE acquisition_sources SET enabled=true WHERE id=CAST(:id AS uuid)"
            ),
            {"id": source_id},
        )


def disable_shicheng_source(connection):
    source_id = managed_shicheng(connection)
    pending = connection.execute(
        text(
            "SELECT count(*) FROM acquisition_jobs WHERE source_id=CAST(:id AS uuid) "
            "AND status IN ('queued','running','retryable')"
        ),
        {"id": source_id},
    ).scalar_one()
    if pending:
        raise SystemExit(
            "Shicheng jobs are active; pause or cancel them before rollback"
        )
    connection.execute(
        text("UPDATE acquisition_sources SET enabled=false WHERE id=CAST(:id AS uuid)"),
        {"id": source_id},
    )


def disable_shicheng():
    engine = create_engine(configuration()["DATABASE_URL"])
    try:
        with engine.begin() as connection:
            disable_shicheng_source(connection)
    finally:
        engine.dispose()
    print("Shicheng disabled; other sources, worker, jobs and evidence retained")


def enable():
    env = configuration()
    if FLAG.exists():
        worker_command(env)
    headers = {
        "Authorization": "Bearer " + env["ACQUISITION_STORAGE_SERVICE_KEY"],
        "apikey": env["ACQUISITION_STORAGE_SERVICE_KEY"],
    }
    with httpx.Client(
        base_url=env["ACQUISITION_STORAGE_URL"], headers=headers
    ) as client:
        for bucket in ("listing-media", "acquisition-staging"):
            response = client.get("/storage/v1/bucket/" + bucket)
            response.raise_for_status()
            if response.json().get("public") is not False:
                raise SystemExit("Acceptance buckets must remain private")
    engine = create_engine(env["DATABASE_URL"])
    try:
        with engine.begin() as connection:
            ensure_shicheng_source(connection)
    finally:
        engine.dispose()
    sync_admin_web()
    if FLAG.exists():
        start_apps()
        return
    baseline = subprocess.check_output(["git", "show", "df5b9f4:" + WORKER], cwd=REPO)
    if RUNTIME.read_bytes() != baseline:
        raise SystemExit(
            "Worker runtime differs from baseline; inspect before enabling"
        )
    engine = create_engine(env["DATABASE_URL"])
    try:
        with engine.begin() as connection:
            rows = [
                dict(r)
                for r in connection.execute(
                    text(
                        "SELECT id::text,adapter_key,enabled,schedule_enabled "
                        "FROM acquisition_sources ORDER BY id FOR UPDATE"
                    )
                ).mappings()
            ]
            if any(row["enabled"] or row["schedule_enabled"] for row in rows):
                raise SystemExit("Acceptance sources are already active; inspect first")
            selected = [row for row in rows if row["adapter_key"] in ADAPTERS]
            if sorted(row["adapter_key"] for row in selected) != sorted(ADAPTERS):
                raise SystemExit("Expected exactly the three approved sources")
            pending = connection.execute(
                text(
                    "SELECT count(*) FROM acquisition_jobs "
                    "WHERE status IN ('queued','running','retryable')"
                )
            ).scalar_one()
            if pending:
                raise SystemExit(
                    "Existing runnable jobs require review before enabling"
                )
            if not BACKUP.exists():
                ORIGINAL.write_bytes(baseline)
                ORIGINAL.chmod(0o600)
                save(
                    BACKUP,
                    {
                        "baseline": "df5b9f4",
                        "sources": rows,
                        "runtime_before_sha256": fingerprint(ORIGINAL),
                    },
                )
            if json.loads(BACKUP.read_text())["sources"] != rows:
                raise SystemExit("Sources differ from saved baseline; inspect first")
            for row in selected:
                connection.execute(
                    text(
                        "UPDATE acquisition_sources SET enabled=true WHERE id=CAST(:id AS uuid)"
                    ),
                    {"id": row["id"]},
                )
            RUNTIME.write_bytes((REPO / WORKER).read_bytes())
    finally:
        engine.dispose()
    save(
        FLAG,
        {
            "runtime_sha256": fingerprint(RUNTIME),
            "environment_sha256": fingerprint(ROOT / "backend-env.json"),
        },
    )
    start_apps()


def disable():
    env = configuration()
    if not FLAG.exists():
        sync_admin_web(restore=True)
        print("Manual acceptance acquisition is already disabled")
        return
    worker_command(env)
    backup = json.loads(BACKUP.read_text())
    if fingerprint(ORIGINAL) != backup["runtime_before_sha256"]:
        raise SystemExit("Worker backup changed; refusing rollback")
    stop_apps(names=("acquisition",))
    engine = create_engine(env["DATABASE_URL"])
    try:
        with engine.begin() as connection:
            for row in backup["sources"]:
                if row["adapter_key"] not in ADAPTERS:
                    continue
                updated = connection.execute(
                    text(
                        "UPDATE acquisition_sources SET enabled=:enabled "
                        "WHERE id=CAST(:id AS uuid) AND enabled=true AND schedule_enabled=false"
                    ),
                    {"id": row["id"], "enabled": row["enabled"]},
                )
                if updated.rowcount != 1:
                    raise SystemExit("Source state changed; inspect before rollback")
    finally:
        engine.dispose()
    RUNTIME.write_bytes(ORIGINAL.read_bytes())
    sync_admin_web(restore=True)
    FLAG.unlink()
    print("Manual acquisition disabled; jobs, evidence and buckets retained")


def worker():
    env = configuration()
    worker_command(env)
    if not FLAG.exists() or any(
        os.environ.get(key) != value for key, value in env.items()
    ):
        raise SystemExit(
            "Worker must be launched with the exact acceptance environment"
        )
    from api.acquisition.worker import run_once
    from api.config import settings
    from api.services.operations import heartbeat_if_due

    if settings.ACQUISITION_WORKER_ID != INSTANCE:
        raise SystemExit("Unexpected worker identity")
    if RUNTIME.resolve() != Path(getfile(run_once)).resolve():
        raise SystemExit("Worker imported source outside the acceptance checkout")
    while True:
        worked = run_once(enqueue_scheduled=False)
        heartbeat_if_due(
            service_name="acquisition_worker",
            instance_id=INSTANCE,
            details={
                "queues": ["acquisition"],
                "manual_only": True,
                "database_port": 55322,
                "storage_port": 55321,
            },
        )
        if not worked:
            time.sleep(max(settings.ACQUISITION_POLL_SECONDS, 0.1))


if __name__ == "__main__":
    actions = {
        "enable": enable,
        "disable": disable,
        "disable-shicheng": disable_shicheng,
        "worker": worker,
    }
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        raise SystemExit("Usage: acquisition.py enable|disable|disable-shicheng|worker")
    actions[sys.argv[1]]()

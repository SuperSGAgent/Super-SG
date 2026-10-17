"""SPEC-038 guarded source update. Only the retained API receives fixture exclusions.

Usage: python advisor_policy.py apply|rollback|check|test-postgres
Rollback runtime before Git revert. Shared environment, workers and data are retained.
"""

import json
import os
import subprocess
import sys
import time
from uuid import UUID, uuid4

import constraint_fidelity as guarded

BASELINE = "adafb8e988c97ca5ee90badf2647ca4571dc6aa8"
BACKUP = "spec038-before"
SOURCES = (
    "apps/api/src/api/config.py",
    "apps/api/src/api/domain/preferences.py",
    "apps/api/src/api/domain/rental_advisor.py",
    "apps/api/src/api/domain/rental_candidate_evidence.py",
    "apps/api/src/api/domain/recommendations.py",
    "apps/api/src/api/domain/search.py",
    "apps/api/src/api/services/rental_advisor.py",
    "apps/api/src/api/services/rental_candidate_evidence.py",
    "apps/api/src/api/services/rental_extraction.py",
    "apps/api/src/api/services/rental_fallback.py",
    "apps/api/src/api/services/rental_preferences.py",
    "apps/api/src/api/services/rental_search.py",
    "apps/api/src/api/services/search.py",
    "apps/api/src/api/services/recommendations.py",
    "apps/api/src/api/routes/rental_chat.py",
    "apps/web/src/lib/search-api.ts",
    "apps/web/src/lib/listing-types.ts",
    "apps/web/src/components/rental-intake.tsx",
    "apps/web/src/components/listing-results.tsx",
)


def targets():
    return {"app/" + source: source for source in SOURCES} | {
        source.replace("apps/web/", "admin-web/"): source
        for source in SOURCES
        if source.startswith("apps/web/")
    }


def exclusions(environment):
    """Use the existing fixture journal; never infer source identity from free text."""
    fixture = json.loads((environment.ROOT / "spec036-fixtures.json").read_text())
    if fixture.get("status") != "retained":
        raise SystemExit("Fixture journal is not retained")
    return str(UUID(fixture["source_id"]))


def start_isolated_api(environment, env, source_ids):
    # Called only while the old API is stopped by the guarded source updater.
    saved = json.loads((environment.ROOT / "pids.json").read_text())
    old = saved.get("api")
    if old and environment.running(old["pid"]):
        raise SystemExit("API is still running; source update must stop it first")
    api = environment.ROOT / "app/apps/api"
    command = [
        str(environment.PYTHON),
        "-m",
        "uvicorn",
        "api.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        "8100",
        "--no-access-log",
    ]
    variables = {
        k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "TMPDIR", "LANG")
    }
    variables.update(
        env, PYTHONPATH=str(api / "src"), ADVISOR_EXCLUDED_SOURCE_IDS=source_ids
    )
    with (environment.ROOT / "logs/api.log").open("a") as log:
        process = subprocess.Popen(
            command,
            cwd=api,
            env=variables,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    time.sleep(1)
    if process.poll() is not None:
        raise SystemExit("API launch failed; inspect private log")
    actual = subprocess.check_output(
        ["ps", "-p", str(process.pid), "-o", "command="], text=True
    ).strip()
    saved["api"] = {"pid": process.pid, "command": actual}
    environment.save(environment.ROOT / "pids.json", saved)
    environment.save(
        environment.ROOT / BACKUP / "api-launch.json",
        {"pid": process.pid, "excluded_source_ids": source_ids},
    )
    print("Started isolated API with source exclusion override")


def update(action):
    environment, env = guarded.runtime()
    ids = exclusions(environment) if action == "apply" else ""
    original = environment.start_apps

    def start():
        # Repeated apply is still a checked restart, keeping the override verifiable.
        environment.stop_apps(("api",))
        start_isolated_api(environment, env, ids)
        original()

    environment.start_apps = start
    try:
        guarded.update(
            action,
            source_targets=targets(),
            baseline=BASELINE,
            backup_name=BACKUP,
            label="SPEC-038",
            services=("api", "web", "admin"),
        )
    finally:
        environment.start_apps = original


def check():
    environment, _ = guarded.runtime()
    backup = environment.ROOT / BACKUP
    manifest = json.loads((backup / "manifest.json").read_text())
    if manifest["business_before"] != environment.business_snapshot() or manifest[
        "environment_hash"
    ] != guarded.digest(environment.ROOT / "backend-env.json"):
        raise SystemExit("Environment identity/configuration changed")
    guarded.check_files(
        environment.ROOT,
        backup,
        manifest,
        manifest["state"],
        guarded.SOURCE_REPO,
        targets(),
    )
    launch = json.loads((backup / "api-launch.json").read_text())
    current = json.loads((environment.ROOT / "pids.json").read_text())["api"]
    expected = exclusions(environment) if manifest["state"] == "after" else ""
    if (
        launch["pid"] != current["pid"]
        or launch["excluded_source_ids"] != expected
        or not environment.running(current["pid"])
    ):
        raise SystemExit("API launch identity or exclusion override changed")
    print(
        "SPEC-038 source hashes, API override, business/configuration and isolated endpoint guards passed"
    )


def test_postgres():
    _, env = guarded.runtime()
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    url = make_url(env["DATABASE_URL"])
    if url.host != "127.0.0.1" or url.port != 55322:
        raise SystemExit("Not the isolated PostgreSQL service")
    name = "acceptance_spec036_tests_" + uuid4().hex
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        variables = {
            k: v
            for k, v in os.environ.items()
            if k in ("PATH", "HOME", "TMPDIR", "LANG")
        }
        variables.update(
            APP_ENV="test",
            DATABASE_URL="sqlite+pysqlite:///:memory:",
            FRONTEND_ORIGIN="http://127.0.0.1:3100",
            PYTHONDONTWRITEBYTECODE="1",
            TEST_DATABASE_URL=url.set(database=name).render_as_string(
                hide_password=False
            ),
        )
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "tests/test_rental_advisor_postgres.py",
                "tests/test_rental_language_postgres.py",
                "tests/test_rental_chat_malformed_fallback.py",
                "tests/test_bounded_workflows.py",
                "tests/test_rental_constraint_fidelity_postgres.py",
            ],
            cwd=guarded.SOURCE_REPO / "apps/api",
            env=variables,
            check=False,
        )
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}"'))
        admin.dispose()
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) == 2 else ""
    if action in ("apply", "rollback"):
        update(action)
    elif action == "check":
        check()
    elif action == "test-postgres":
        test_postgres()
    else:
        raise SystemExit(__doc__)

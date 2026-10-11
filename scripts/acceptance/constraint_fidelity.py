"""SPEC-036 source-only acceptance update and explicitly synthetic fixtures.

Usage: python constraint_fidelity.py apply|rollback|seed|check|test-postgres
Run rollback before Git revert. Never edits environment/bucket configuration or
existing listing facts/preferences/snapshots. The retained worker is not restarted.
"""

import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

SOURCES = (
    "apps/api/src/api/domain/furnishing.py",
    "apps/api/src/api/domain/preferences.py",
    "apps/api/src/api/domain/screening.py",
    "apps/api/src/api/domain/search.py",
    "apps/api/src/api/services/rental_search.py",
    "apps/api/src/api/services/rental_extraction.py",
    "apps/api/src/api/services/rental_fallback.py",
    "apps/api/src/api/services/search.py",
    "apps/api/src/api/services/recommendations.py",
    "apps/web/src/lib/search-api.ts",
    "apps/web/src/components/rental-intake.tsx",
    "apps/web/src/components/listing-results.tsx",
)
BASELINE = "3802d86722ca064c157837757dab24816cc11df5"
SOURCE_REPO = Path(__file__).resolve().parents[2]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def targets():
    return {"app/" + source: source for source in SOURCES} | {
        source.replace("apps/web/", "admin-web/"): source
        for source in SOURCES
        if source.startswith("apps/web/")
    }


def runtime():
    # Managed worktrees must use the retained primary checkout's environment
    # helpers; resolving ROOT from a worktree would target the wrong directory.
    common = Path(
        subprocess.check_output(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=SOURCE_REPO,
            text=True,
        ).strip()
    )
    primary = common.parent
    sys.path.insert(0, str(primary / "scripts/acceptance"))
    import environment
    from acquisition import configuration

    if environment.REPO != primary:
        raise SystemExit("Acceptance helper identity differs")
    env = configuration()  # Exact loopback port, project, bucket and credential guard.
    return environment, env


def check_files(root, backup, manifest, desired, candidate_root, source_targets=None):
    mapping = targets() if source_targets is None else source_targets
    if set(manifest["files"]) != set(mapping):
        raise SystemExit("Unexpected source allowlist")
    allowed = (
        ("before", "after")
        if manifest["state"] == "transition"
        else (manifest["state"],)
    )
    for target, source in mapping.items():
        hashes = manifest["files"][target]
        if not (root / target).resolve().is_relative_to(root.resolve()):
            raise SystemExit("Target escaped the acceptance root")
        if digest(root / target) not in [hashes[state] for state in allowed]:
            raise SystemExit(f"Runtime changed: {target}")
        if digest(backup / target) != hashes["before"]:
            raise SystemExit(f"Backup changed: {target}")
        if desired == "after" and (
            hashes["after"] is None
            or digest(candidate_root / source) != hashes["after"]
        ):
            raise SystemExit(
                f"Candidate changed: {source}; roll back before applying a new version"
            )


def update(
    action,
    *,
    source_targets=None,
    baseline=BASELINE,
    backup_name="spec036-before",
    label="SPEC-036",
    services=("api", "web", "admin"),
):
    environment, _ = runtime()
    root = environment.ROOT
    mapping = targets() if source_targets is None else source_targets
    backup = root / backup_name
    if backup.parent != root:
        raise SystemExit("Backup must be inside the retained acceptance root")
    journal = backup / "manifest.json"
    if not journal.exists():
        if action != "apply":
            raise SystemExit("No SPEC-036 baseline journal")
        baseline_files = {}
        for target, source in mapping.items():
            result = subprocess.run(
                ["git", "show", f"{baseline}:{source}"],
                cwd=SOURCE_REPO,
                capture_output=True,
                check=False,
            )
            expected = (
                hashlib.sha256(result.stdout).hexdigest()
                if result.returncode == 0
                else None
            )
            if digest(root / target) != expected:
                raise SystemExit(f"Runtime differs from approved baseline: {target}")
            if digest(SOURCE_REPO / source) is None:
                raise SystemExit(f"Missing candidate: {source}")
            baseline_files[target] = {
                "before": expected,
                "after": digest(SOURCE_REPO / source),
            }
        backup.mkdir(mode=0o700)
        for target in baseline_files:
            if (root / target).exists():
                saved = backup / target
                saved.parent.mkdir(parents=True, exist_ok=True)
                saved.write_bytes((root / target).read_bytes())
        environment.save(
            journal,
            {
                "baseline": baseline,
                "state": "before",
                "environment_hash": digest(root / "backend-env.json"),
                "business_before": environment.business_snapshot(),
                "files": baseline_files,
                "versions": [],
            },
        )
    manifest = json.loads(journal.read_text())
    if (
        manifest["environment_hash"] != digest(root / "backend-env.json")
        or manifest["business_before"] != environment.business_snapshot()
    ):
        raise SystemExit("Environment identity/configuration changed")
    desired = "after" if action == "apply" else "before"
    if desired == "after" and manifest["state"] == "before":
        # A checked rollback permits a new candidate without replacing the baseline.
        for target, source in mapping.items():
            manifest["files"][target]["after"] = digest(SOURCE_REPO / source)
    check_files(root, backup, manifest, desired, SOURCE_REPO, mapping)
    if manifest["state"] == desired:
        environment.start_apps()
        print("Requested source state already present")
        return
    environment.stop_apps(services)
    manifest["state"] = "transition"
    environment.save(journal, manifest)
    for target, source in mapping.items():
        destination = root / target
        if desired == "before" and manifest["files"][target]["before"] is None:
            destination.unlink(missing_ok=True)
        else:
            content = SOURCE_REPO / source if desired == "after" else backup / target
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content.read_bytes())
    manifest["state"] = desired
    manifest["versions"].append(
        {
            "at": datetime.now(UTC).isoformat(),
            "action": action,
            "source_sha": subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=SOURCE_REPO, text=True
            ).strip(),
            "hashes": {target: digest(root / target) for target in mapping},
        }
    )
    environment.save(journal, manifest)
    environment.start_apps()
    print(
        f"{label} {action} complete; data, buckets, configuration and worker retained"
    )


def seed():
    environment, env = runtime()
    marker = environment.ROOT / "spec036-fixtures.json"
    if marker.exists():
        if json.loads(marker.read_text()).get("status") != "retained":
            raise SystemExit(
                "Interrupted fixture seed; inspect the journal before proceeding"
            )
        print("Existing synthetic fixtures retained; no rewrite")
        return
    sys.path.insert(0, str(SOURCE_REPO / "apps/api/src"))
    from api.persistence.models import (
        Listing,
        ListingObservation,
        ListingSource,
        Property,
        Unit,
    )
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    source = uuid4()
    now = datetime.now(UTC)
    engine = create_engine(env["DATABASE_URL"])
    with Session(engine) as session, session.begin():
        if session.scalar(
            select(ListingSource).where(
                ListingSource.name == "SPEC-036 synthetic acceptance"
            )
        ):
            raise SystemExit(
                "Fixture source exists without journal; refusing duplication"
            )
        session.add(
            ListingSource(
                id=source, source_type="manual", name="SPEC-036 synthetic acceptance"
            )
        )
        records = []
        for name, address, furnishing, rent, bedrooms in (
            ("A 全家具", "SPEC036 A Toa Payoh", "furnished", 1236, 2),
            ("B 区外全家具", "SPEC036 B Jurong East", "furnished", 1236, 2),
            ("C 部分家具", "SPEC036 C Toa Payoh", "partially_furnished", 1236, 2),
            ("D 家具未知", "SPEC036 D Toa Payoh", None, 1236, 2),
            ("E 超预算", "SPEC036 E Toa Payoh", "furnished", 3500, 2),
            ("F 卧室不足", "SPEC036 F Toa Payoh", "furnished", 1236, 1),
        ):
            listing_id = uuid4()
            session.add(
                Listing(
                    id=listing_id,
                    source_id=source,
                    external_listing_id=f"spec036-{name[0]}",
                    unit=Unit(
                        property=Property(
                            name="Synthetic acceptance only",
                            address=address,
                            property_type="hdb_block",
                        )
                    ),
                    listing_type="whole_unit",
                    status="active",
                    publication_status="published",
                    published_at=now,
                    observations=[
                        ListingObservation(
                            observed_at=now,
                            title=f"[SPEC036 验收样本] {name}",
                            description="合成测试房源，不是真实出租信息。",
                            asking_rent=rent,
                            currency="SGD",
                            bedrooms=bedrooms,
                            furnishing=furnishing,
                            max_occupants=3,
                            normalization_rule_set_version="spec-002-v1",
                            source_provenance="approved",
                            normalization_metadata={"fields": {}},
                        )
                    ],
                )
            )
            records.append({"id": str(listing_id), "name": name})
        # A prepared private journal precedes commit, so interrupted seed is traceable.
        environment.save(
            marker,
            {"status": "prepared", "source_id": str(source), "listings": records},
        )
    environment.save(
        marker, {"status": "retained", "source_id": str(source), "listings": records}
    )
    engine.dispose()
    print("Six new synthetic fixtures retained; no existing records changed")


def test_postgres(extra_test_files=()):
    _, env = runtime()
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    url = make_url(env["DATABASE_URL"])
    name = "acceptance_spec036_tests_" + uuid4().hex
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        process_env = {
            k: v
            for k, v in os.environ.items()
            if k in ("PATH", "HOME", "TMPDIR", "LANG")
        }
        process_env.update(
            APP_ENV="test",
            DATABASE_URL="sqlite+pysqlite:///:memory:",
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONPATH=str(SOURCE_REPO / "apps/api/src"),
            FRONTEND_ORIGIN="http://127.0.0.1:3100",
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
                str(
                    SOURCE_REPO
                    / "apps/api/tests/test_rental_constraint_fidelity_postgres.py"
                ),
                str(
                    SOURCE_REPO
                    / "apps/api/tests/test_rental_chat_malformed_fallback.py"
                ),
                *(
                    str(SOURCE_REPO / "apps/api/tests" / name)
                    for name in extra_test_files
                ),
            ],
            cwd="/tmp",
            env=process_env,
            check=False,
        )
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}"'))
        admin.dispose()
    raise SystemExit(result.returncode)


def main(action):
    if action in {"apply", "rollback"}:
        update(action)
    elif action == "seed":
        seed()
    elif action == "test-postgres":
        test_postgres()
    elif action == "check":
        environment, _ = runtime()
        journal = json.loads(
            (environment.ROOT / "spec036-before/manifest.json").read_text()
        )
        assert journal["business_before"] == environment.business_snapshot()
        assert journal["environment_hash"] == digest(
            environment.ROOT / "backend-env.json"
        )
        check_files(
            environment.ROOT,
            environment.ROOT / "spec036-before",
            journal,
            journal["state"],
            SOURCE_REPO,
        )
        print(
            "Runtime hashes, business identity/config hashes and isolated configuration guards passed"
        )
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) == 2 else "")

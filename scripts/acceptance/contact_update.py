"""Apply/roll back only the retained acceptance contact repair, with drift guards.

No crawl, backfill, migration, bucket or business configuration operations.
Run rollback before reverting the Git commit. Interrupted transitions can resume.
"""

import json
import sys

from acquisition import SHICHENG_BEFORE, configuration
from environment import REPO, ROOT, save, start_apps, stop_apps
from rental_update import digest
from sqlalchemy import create_engine, text

BACKUP = ROOT / "contact-repair-before"
MANIFEST = BACKUP / "manifest.json"
SOURCES = (
    "apps/api/src/api/acquisition/adapters/shichengzufang.py",
    "apps/api/src/api/acquisition/shicheng_contacts.py",
    "apps/api/src/api/acquisition/repository.py",
    "apps/api/src/api/acquisition/routes.py",
    "apps/api/src/api/acquisition/schemas.py",
    "apps/api/src/api/acquisition/service.py",
    "apps/web/src/lib/acquisition-api.ts",
    "apps/web/src/components/admin/acquisition/acquisition-review.tsx",
    "apps/web/src/components/admin/acquisition/acquisition-contacts.tsx",
)


def targets():
    return {"app/" + source: source for source in SOURCES} | {
        source.replace("apps/web/", "admin-web/"): source
        for source in SOURCES
        if source.startswith("apps/web/")
    }


def source_state(connection, source_id):
    row = (
        connection.execute(
            text("""
        SELECT adapter_key,allowed_domain,configuration,enabled,schedule_enabled
        FROM acquisition_sources WHERE id=CAST(:id AS uuid)
    """),
            {"id": source_id},
        )
        .mappings()
        .one()
    )
    if (row["adapter_key"], row["allowed_domain"], row["schedule_enabled"]) != (
        "shichengzufang",
        "www.shichengzufang.com",
        False,
    ):
        raise SystemExit("Source identity or schedule changed")
    return dict(row)


def idle(connection):
    if connection.scalar(
        text(
            "SELECT EXISTS(SELECT 1 FROM acquisition_jobs WHERE status IN ('queued','running','retryable','paused'))"
        )
    ):
        raise SystemExit(
            "Active acceptance jobs; finish or cancel them before updating"
        )


def main(action):
    if action not in {"apply", "rollback"}:
        raise SystemExit("Usage: contact_update.py apply|rollback")
    env = configuration()
    engine = create_engine(env["DATABASE_URL"])
    source_id = json.loads(SHICHENG_BEFORE.read_text())["source_id"]
    with engine.begin() as connection:
        idle(connection)
        current = source_state(connection, source_id)
        if not MANIFEST.exists():
            if (
                action != "apply"
                or current["configuration"].get("parserVersion")
                != "shichengzufang-html-v5"
            ):
                raise SystemExit("No compatible baseline for contact repair")
            BACKUP.mkdir(mode=0o700, exist_ok=False)
            after = current | {
                "configuration": current["configuration"]
                | {"parserVersion": "shichengzufang-html-v6"}
            }
            manifest = {
                "baseline": "78555a6",
                "state": "before",
                "source_id": source_id,
                "environment_hash": digest(ROOT / "backend-env.json"),
                "source": {"before": current, "after": after},
                "files": {},
            }
            for target, source in targets().items():
                original = ROOT / target
                manifest["files"][target] = {
                    "before": digest(original),
                    "after": digest(REPO / source),
                }
                if original.exists():
                    backup = BACKUP / target
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    backup.write_bytes(original.read_bytes())
            save(MANIFEST, manifest)
    manifest = json.loads(MANIFEST.read_text())
    desired = "after" if action == "apply" else "before"
    allowed = (
        ("before", "after")
        if manifest["state"] == "transition"
        else (manifest["state"],)
    )
    if manifest["source_id"] != source_id or manifest["environment_hash"] != digest(
        ROOT / "backend-env.json"
    ):
        raise SystemExit("Acceptance environment changed")
    if current not in [manifest["source"][state] for state in allowed]:
        raise SystemExit("Acceptance source changed")
    for target, source in targets().items():
        hashes = manifest["files"][target]
        if digest(ROOT / target) not in [hashes[state] for state in allowed]:
            raise SystemExit(f"Runtime changed: {target}")
        if digest(BACKUP / target) != hashes["before"]:
            raise SystemExit(f"Backup changed: {target}")
        if action == "apply" and (
            hashes["after"] is None or digest(REPO / source) != hashes["after"]
        ):
            raise SystemExit(f"Candidate changed: {source}")
    if manifest["state"] == desired:
        start_apps()
        print("Requested contact repair state already present")
        return
    stop_apps()
    with engine.begin() as connection:
        # Prevent a job insertion/claim racing the final check and source update.
        connection.execute(
            text("LOCK TABLE acquisition_jobs IN SHARE ROW EXCLUSIVE MODE")
        )
        idle(connection)
        if source_state(connection, source_id) != current:
            raise SystemExit("Acceptance source changed during stop")
        manifest["state"] = "transition"
        save(MANIFEST, manifest)
        for target, source in targets().items():
            destination = ROOT / target
            if desired == "before" and manifest["files"][target]["before"] is None:
                destination.unlink(missing_ok=True)
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                content = REPO / source if desired == "after" else BACKUP / target
                destination.write_bytes(content.read_bytes())
        connection.execute(
            text(
                "UPDATE acquisition_sources SET configuration=CAST(:config AS jsonb) WHERE id=CAST(:id AS uuid)"
            ),
            {
                "id": source_id,
                "config": json.dumps(manifest["source"][desired]["configuration"]),
            },
        )
    manifest["state"] = desired
    save(MANIFEST, manifest)
    engine.dispose()
    start_apps()
    print(f"Contact repair {action} complete; existing evidence and data retained")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) == 2 else "")

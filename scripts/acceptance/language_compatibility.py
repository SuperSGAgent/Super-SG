"""Guarded SPEC-037 follow-up. No data fixtures or configuration edits.

Usage: python language_compatibility.py apply|rollback|check|test-postgres
Rollback this follow-up before rolling back SPEC-036 or reverting its code.
"""

import json
import sys

import constraint_fidelity as guarded

BASELINE = "799e33e"
BACKUP = "spec037-before"
SOURCES = (
    "apps/api/src/api/domain/rental_language.py",
    "apps/api/src/api/domain/preferences.py",
    "apps/api/src/api/domain/screening.py",
    "apps/api/src/api/domain/search.py",
    "apps/api/src/api/services/rental_extraction.py",
    "apps/api/src/api/services/rental_fallback.py",
    "apps/api/src/api/services/rental_search.py",
    "apps/api/src/api/services/rental_preferences.py",
    "apps/api/src/api/routes/rental_chat.py",
    "apps/web/src/lib/search-api.ts",
)


def targets():
    return {"app/" + source: source for source in SOURCES} | {
        "admin-web/src/lib/search-api.ts": "apps/web/src/lib/search-api.ts"
    }


def check():
    environment, _ = guarded.runtime()
    backup = environment.ROOT / BACKUP
    manifest = json.loads((backup / "manifest.json").read_text())
    if manifest["business_before"] != environment.business_snapshot():
        raise SystemExit("Business identity/configuration changed")
    if manifest["environment_hash"] != guarded.digest(
        environment.ROOT / "backend-env.json"
    ):
        raise SystemExit("Acceptance configuration changed")
    guarded.check_files(
        environment.ROOT,
        backup,
        manifest,
        manifest["state"],
        guarded.SOURCE_REPO,
        targets(),
    )
    print("SPEC-037 runtime hashes and isolation guards passed")


def main(action):
    if action in {"apply", "rollback"}:
        guarded.update(
            action,
            source_targets=targets(),
            baseline=BASELINE,
            backup_name=BACKUP,
            label="SPEC-037",
            services=("api", "web", "admin"),
        )
    elif action == "check":
        check()
    elif action == "test-postgres":
        guarded.test_postgres(("test_rental_language_postgres.py",))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) == 2 else "")

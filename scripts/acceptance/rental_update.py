"""Hash-checked source-only repair of the retained acceptance stack.

No database, bucket, environment or model configuration writes. Run rollback before
Git revert; a changed file belonging to another tool is never overwritten.
"""

import json
import sys
from pathlib import Path

from environment import REPO, ROOT, guard, save, start_apps, stop_apps

BACKUP = ROOT / "rental-repair-before"
MANIFEST = BACKUP / "manifest.json"
BASELINE = "aaffdc2"
SOURCES = [
    "apps/api/src/api/domain/preferences.py",
    "apps/api/src/api/llm/contracts.py",
    "apps/api/src/api/llm/diagnostics.py",
    "apps/api/src/api/llm/openai_compatible.py",
    "apps/api/src/api/routes/rental_chat.py",
    "apps/api/src/api/services/rental_extraction.py",
    "apps/api/src/api/services/rental_fallback.py",
    "apps/api/src/api/services/rental_preferences.py",
    "apps/web/src/lib/rental-feedback.ts",
    "apps/web/src/lib/search-api.ts",
    "apps/web/src/components/rental-intake.tsx",
]


def digest(path: Path):
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def targets():
    return {"app/" + source: source for source in SOURCES} | {
        source.replace("apps/web/", "admin-web/"): source
        for source in SOURCES
        if source.startswith("apps/web/")
    }


def main(action):
    guard()
    env_path = ROOT / "backend-env.json"
    env = json.loads(env_path.read_text())
    assert "127.0.0.1:55322/" in env["DATABASE_URL"]
    assert env["ACQUISITION_STORAGE_URL"] == "http://127.0.0.1:55321"
    if action not in {"apply", "rollback"}:
        raise SystemExit("Usage: rental_update.py apply|rollback")
    if not MANIFEST.exists():
        if action != "apply":
            raise SystemExit("No saved rental repair to roll back")
        BACKUP.mkdir(mode=0o700, exist_ok=False)
        manifest = {
            "baseline": BASELINE,
            "applied": False,
            "environment_hash": digest(env_path),
            "files": {},
            "candidates": [],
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
    if manifest["environment_hash"] != digest(env_path):
        raise SystemExit("Acceptance configuration changed; inspect before restarting")
    applying = action == "apply"
    expected = "after" if manifest["applied"] else "before"
    for target, fingerprints in manifest["files"].items():
        if digest(ROOT / target) != fingerprints[expected]:
            raise SystemExit(f"Runtime file changed; refusing to overwrite: {target}")
        if not applying and fingerprints["before"] != digest(BACKUP / target):
            raise SystemExit(f"Backup changed; refusing rollback: {target}")
    candidate = {target: digest(REPO / source) for target, source in targets().items()}
    if applying and any(value is None for value in candidate.values()):
        raise SystemExit("Candidate source is missing")
    if manifest["applied"] == applying:
        if applying and any(
            candidate[target] != item["after"]
            for target, item in manifest["files"].items()
        ):
            raise SystemExit(
                "Candidate changed; roll back the runtime before applying a new candidate"
            )
        print("Requested rental runtime state already present")
        return
    if applying:
        # After a verified rollback a repaired candidate may be applied, retaining
        # the original baseline backup and every applied fingerprint set.
        manifest["candidates"].append(candidate)
        for target, value in candidate.items():
            manifest["files"][target]["after"] = value
    stop_apps()
    for target, source in targets().items():
        destination = ROOT / target
        if applying:
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes((REPO / source).read_bytes())
        elif manifest["files"][target]["before"] is None:
            destination.unlink()
        else:
            destination.write_bytes((BACKUP / target).read_bytes())
    manifest["applied"] = applying
    save(MANIFEST, manifest)
    start_apps()
    print(f"Rental repair {action} complete; acceptance sources only")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) == 2 else "")

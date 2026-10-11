"""Apply/undo the approved vision repair to the retained acceptance stack only.

No database or Storage writes. Back up exact runtime sources and the one model setting.
Never copy .env files or change the repository's global model default.
"""

import hashlib
import json
import sys
from pathlib import Path

from environment import REPO, ROOT, guard, save, start_apps, stop_apps

BACKUP = ROOT / "vision-repair-before"
MANIFEST = BACKUP / "manifest.json"
BASELINE = "5e34e0f"
SOURCES = [
    "apps/api/src/api/domain/media.py",
    "apps/api/src/api/routes/owner_listing.py",
    "apps/api/src/api/services/media_analysis.py",
    "apps/web/src/lib/owner-api.ts",
    "apps/web/src/components/owner-listing-intake.tsx",
]
MODEL_KEY = "LLM_VISION_MODEL"
MODEL = "qwen3-vl-plus"


def digest(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def targets():
    result = {"app/" + source: source for source in SOURCES}
    result.update(
        {
            source.replace("apps/web/", "admin-web/"): source
            for source in SOURCES
            if source.startswith("apps/web/")
        }
    )
    return result


def main(action):
    guard()
    env_path = ROOT / "backend-env.json"
    env = json.loads(env_path.read_text())
    assert "127.0.0.1:55322/" in env["DATABASE_URL"]
    assert env["ACQUISITION_STORAGE_URL"] == "http://127.0.0.1:55321"
    if action not in {"apply", "rollback"}:
        raise SystemExit("Usage: vision_update.py apply|rollback")
    if not MANIFEST.exists():
        if action != "apply":
            raise SystemExit("No saved vision repair to roll back")
        BACKUP.mkdir(mode=0o700, exist_ok=False)
        manifest = {
            "baseline": BASELINE,
            "model_was_set": MODEL_KEY in env,
            "previous_model": env.get(MODEL_KEY),
            "applied": False,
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
    applying = action == "apply"
    expected = "after" if manifest["applied"] else "before"
    for target, fingerprints in manifest["files"].items():
        if digest(ROOT / target) != fingerprints[expected]:
            raise SystemExit(f"Runtime file changed; refusing to overwrite: {target}")
    current_model = env.get(MODEL_KEY)
    expected_model = MODEL if manifest["applied"] else manifest["previous_model"]
    if current_model != expected_model:
        raise SystemExit("Acceptance model setting changed; inspect before replacing")
    if manifest["applied"] == applying:
        print("Requested vision runtime state already present")
        return
    if applying:
        for target, source in targets().items():
            if digest(REPO / source) != manifest["files"][target]["after"]:
                raise SystemExit(
                    f"Candidate changed since backup; inspect before applying: {source}"
                )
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
    if applying:
        env[MODEL_KEY] = MODEL
    elif manifest["model_was_set"]:
        env[MODEL_KEY] = manifest["previous_model"]
    else:
        env.pop(MODEL_KEY, None)
    save(env_path, env)
    manifest["applied"] = applying
    save(MANIFEST, manifest)
    start_apps()
    print(
        f"Vision repair {action} complete; only acceptance sources/model setting changed"
    )


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) == 2 else "")

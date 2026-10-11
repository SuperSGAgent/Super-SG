"""Enable the navigation bridge only in the retained local acceptance frontend.

Keep token/config files private. Unknown runtime edits are never overwritten.
The running Next dev server reloads these source and public-link setting changes.
"""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

from environment import REPO, ROOT, guard, save

BACKUP = ROOT / "admin-entry-before"
MANIFEST = BACKUP / "manifest.json"
SOURCE = "apps/web/src/components/app-shell.tsx"
TARGET = "app/" + SOURCE
ENV = "app/apps/web/.env.local"
SETTING = "NEXT_PUBLIC_ACCEPTANCE_ADMIN_URL="
URL = "http://127.0.0.1:3101/admin/acquisition"


def digest(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(action):
    guard()
    if action not in {"apply", "rollback"}:
        raise SystemExit("Usage: admin_entry_update.py apply|rollback")
    if not MANIFEST.exists():
        if action != "apply":
            raise SystemExit("No saved admin entry to roll back")
        baseline = subprocess.check_output(
            ["git", "show", "e7e5ff8:" + SOURCE], cwd=REPO
        )
        if (ROOT / TARGET).read_bytes() != baseline:
            raise SystemExit("Runtime source differs from baseline; inspect first")
        before_env = (ROOT / ENV).read_text()
        if any(line.startswith(SETTING) for line in before_env.splitlines()):
            raise SystemExit("Acceptance navigation already configured; inspect first")
        if "NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8100" not in before_env:
            raise SystemExit("Unexpected acceptance API destination")
        for line in before_env.splitlines():
            if line.startswith("NEXT_PUBLIC_API_TOKEN=") and line.split("=", 1)[1]:
                raise SystemExit("Public acceptance frontend contains an admin token")
        BACKUP.mkdir(mode=0o700)
        manifest = {"baseline": "e7e5ff8", "applied": False, "files": {}}
        after = {
            TARGET: (REPO / SOURCE).read_bytes(),
            ENV: (before_env.rstrip("\n") + "\n" + SETTING + URL + "\n").encode(),
        }
        for target, candidate in after.items():
            for folder, content in (
                ("before", (ROOT / target).read_bytes()),
                ("after", candidate),
            ):
                path = BACKUP / folder / target
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
                path.chmod(0o600)
            manifest["files"][target] = {
                folder: digest(BACKUP / folder / target)
                for folder in ("before", "after")
            }
        save(MANIFEST, manifest)
    manifest = json.loads(MANIFEST.read_text())
    expected = "after" if manifest["applied"] else "before"
    desired = "after" if action == "apply" else "before"
    for target, hashes in manifest["files"].items():
        if digest(ROOT / target) != hashes[expected]:
            raise SystemExit(f"Runtime changed; refusing to overwrite: {target}")
        if digest(BACKUP / desired / target) != hashes[desired]:
            raise SystemExit(f"Backup changed; refusing to overwrite: {target}")
    if (
        action == "apply"
        and digest(REPO / SOURCE) != manifest["files"][TARGET]["after"]
    ):
        raise SystemExit("Candidate changed; inspect before applying")
    if manifest["applied"] == (action == "apply"):
        print("Requested acceptance navigation state already present")
        return
    for target in manifest["files"]:
        destination = ROOT / target
        destination.write_bytes((BACKUP / desired / target).read_bytes())
        destination.chmod(0o600)
    manifest["applied"] = action == "apply"
    save(MANIFEST, manifest)
    print(f"Acceptance navigation {action} complete; only the 3100 frontend changed")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) == 2 else "")

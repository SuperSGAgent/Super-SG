"""Retained, local SPEC-034/035 environment; never targets the business project.

Run with apps/api/.venv/bin/python. Runtime files and credentials stay outside Git.
"""

import hashlib
import io
import json
import os
import signal
import socket
import subprocess
import sys
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROOT = REPO.parent / "super-sg-acceptance-034-035"
PROJECT = "super-sg-acceptance-034-035"
CLI = REPO / "node_modules/.bin/supabase"
PYTHON = REPO / "apps/api/.venv/bin/python"
PORTS = (3100, 3101, 8100, 55320, 55321, 55322, 55323, 55324)


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    path.chmod(0o600)


def business_snapshot():
    files = ("apps/api/.env", "apps/web/.env.local", "supabase/config.toml")
    containers = json.loads(
        subprocess.check_output(
            [
                "docker",
                "inspect",
                "supabase_db_super-sg-agent",
                "supabase_storage_super-sg-agent",
                "supabase_auth_super-sg-agent",
            ]
        )
    )
    return {
        "files": {
            f: hashlib.sha256((REPO / f).read_bytes()).hexdigest()
            for f in files
            if (REPO / f).exists()
        },
        "containers": {
            c["Name"]: {"id": c["Id"], "started": c["State"]["StartedAt"]}
            for c in containers
        },
    }


def initialize():
    if ROOT.exists():
        raise SystemExit(f"Refusing to replace retained environment: {ROOT}")
    for port in PORTS:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
    ROOT.mkdir(mode=0o700)
    for name in ("logs", "fixtures", "supabase", "app"):
        (ROOT / name).mkdir()
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
    ).strip()
    archive = subprocess.check_output(["git", "archive", revision], cwd=REPO)
    with tarfile.open(fileobj=io.BytesIO(archive)) as source:
        source.extractall(ROOT / "app", filter="data")
    # Separate source/build directories prevent loading business .env files or touching .next.
    import shutil

    shutil.copytree(ROOT / "app/apps/web", ROOT / "admin-web")
    for directory in (ROOT / "app/apps/web", ROOT / "admin-web"):
        (directory / "node_modules").symlink_to(
            REPO / "apps/web/node_modules", target_is_directory=True
        )
    (ROOT / "app/node_modules").symlink_to(
        REPO / "node_modules", target_is_directory=True
    )
    config = (REPO / "supabase/config.toml").read_text()
    config = config.replace(
        'project_id = "super-sg-agent"', f'project_id = "{PROJECT}"'
    )
    config = config.replace("5432", "5532").replace(":3000", ":3100")
    config = config.replace(
        "[edge_runtime]\nenabled = true", "[edge_runtime]\nenabled = false"
    )
    config = config.replace(
        "[analytics]\nenabled = true", "[analytics]\nenabled = false"
    )
    config = config.replace(
        "[storage.vector]\nenabled = true", "[storage.vector]\nenabled = false"
    )
    (ROOT / "supabase/config.toml").write_text(config)
    (ROOT / "supabase/seed.sql").write_text(
        "-- Acceptance only; fixtures are created explicitly.\n"
    )
    save(
        ROOT / "manifest.json",
        {
            "project": PROJECT,
            "source_revision": revision,
            "root": str(ROOT),
            "ports": PORTS,
        },
    )
    save(ROOT / "business-before.json", business_snapshot())
    print(f"Initialized {ROOT} from {revision[:12]}")


def guard():
    manifest = json.loads((ROOT / "manifest.json").read_text())
    assert manifest["project"] == PROJECT and manifest["root"] == str(ROOT)
    assert f'project_id = "{PROJECT}"' in (ROOT / "supabase/config.toml").read_text()


def supabase_start():
    guard()
    # CLI success output contains credentials. Capture privately, never echo or log it.
    started = subprocess.run(
        [str(CLI), "start", "--workdir", str(ROOT)],
        capture_output=True,
        text=True,
        check=False,
    )
    if started.returncode:
        raise SystemExit("Isolated Supabase failed to start; inspect its containers")
    result = subprocess.run(
        [str(CLI), "status", "--workdir", str(ROOT), "-o", "json"],
        capture_output=True,
        text=True,
        check=True,
    )
    save(ROOT / "supabase-secrets.json", json.loads(result.stdout))
    print("Isolated Supabase started; credentials saved privately.")


def running(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def start_apps():
    guard()
    env = json.loads((ROOT / "backend-env.json").read_text())
    assert "127.0.0.1:55322/" in env["DATABASE_URL"]
    assert env["ACQUISITION_STORAGE_URL"] == "http://127.0.0.1:55321"
    saved = (
        json.loads((ROOT / "pids.json").read_text())
        if (ROOT / "pids.json").exists()
        else {}
    )
    api = ROOT / "app/apps/api"
    commands = {
        "api": (
            [
                str(PYTHON),
                "-m",
                "uvicorn",
                "api.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8100",
                "--no-access-log",
            ],
            api,
            env | {"PYTHONPATH": str(api / "src")},
        ),
        "web": (
            [
                str(REPO / "apps/web/node_modules/.bin/next"),
                "dev",
                "--webpack",
                "--hostname",
                "127.0.0.1",
                "--port",
                "3100",
            ],
            ROOT / "app/apps/web",
            {},
        ),
        "admin": (
            [
                str(REPO / "apps/web/node_modules/.bin/next"),
                "dev",
                "--webpack",
                "--hostname",
                "127.0.0.1",
                "--port",
                "3101",
            ],
            ROOT / "admin-web",
            {},
        ),
    }
    if (ROOT / "acquisition-enabled.json").exists():
        from acquisition import worker_command

        commands["acquisition"] = worker_command(env)
    # Do not inherit business settings or provider secrets from the invoking shell.
    base = {
        key: os.environ[key]
        for key in ("PATH", "HOME", "TMPDIR", "LANG")
        if key in os.environ
    }
    for name, (command, directory, variables) in commands.items():
        old = saved.get(name)
        if old and running(old["pid"]):
            actual = subprocess.check_output(
                ["ps", "-p", str(old["pid"]), "-o", "command="], text=True
            ).strip()
            if actual != old["command"]:
                raise SystemExit(
                    f"PID identity changed for {name}; inspect before restarting"
                )
            print(f"{name} already running")
            continue
        with (ROOT / f"logs/{name}.log").open("a") as log:
            process = subprocess.Popen(
                command,
                cwd=directory,
                env=base | variables,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        # Record after process exec so stop cannot mistake an unrelated reused PID.
        import time

        time.sleep(1)
        if process.poll() is not None:
            raise SystemExit(f"{name} failed; inspect its private log")
        actual = subprocess.check_output(
            ["ps", "-p", str(process.pid), "-o", "command="], text=True
        ).strip()
        saved[name] = {"pid": process.pid, "command": actual}
        save(ROOT / "pids.json", saved)
        print(f"Started {name} (PID {process.pid})")


def stop_apps(names: tuple[str, ...] | None = None):
    import time

    guard()
    all_saved = json.loads((ROOT / "pids.json").read_text())
    saved = {
        name: record
        for name, record in all_saved.items()
        if names is None or name in names
    }
    for name, record in saved.items():
        if not running(record["pid"]):
            continue
        actual = subprocess.check_output(
            ["ps", "-p", str(record["pid"]), "-o", "command="], text=True
        ).strip()
        if actual != record["command"]:
            raise SystemExit(f"PID identity changed for {name}; refusing to signal it")
        os.killpg(record["pid"], signal.SIGTERM)
    deadline = time.monotonic() + 10
    while any(running(record["pid"]) for record in saved.values()):
        if time.monotonic() >= deadline:
            raise SystemExit(
                "Acceptance processes still stopping; retry after inspecting PIDs"
            )
        time.sleep(0.1)
    save(
        ROOT / "pids.json",
        {name: record for name, record in all_saved.items() if name not in saved},
    )
    print(
        f"Stopped acceptance processes: {', '.join(saved)}; data and objects retained."
    )


def renew_roles():
    """Refresh only the two existing acceptance role capabilities, then restart apps."""
    import time

    import jwt

    guard()
    keys = json.loads((ROOT / "supabase-secrets.json").read_text())
    tokens = json.loads((ROOT / "role-tokens.json").read_text())
    for role, token in tokens.items():
        claims = jwt.decode(
            token,
            keys["JWT_SECRET"],
            algorithms=["HS256"],
            audience="authenticated",
            issuer="http://127.0.0.1:55321/auth/v1",
            options={"verify_exp": False},
        )
        claims.update(iat=int(time.time()), exp=int(time.time()) + 7 * 86400)
        tokens[role] = jwt.encode(claims, keys["JWT_SECRET"], algorithm="HS256")
    save(ROOT / "role-tokens.json", tokens)
    path = ROOT / "admin-web/.env.local"
    lines = path.read_text().splitlines()
    path.write_text(
        "\n".join(
            "NEXT_PUBLIC_API_TOKEN=" + tokens["reviewer"]
            if line.startswith("NEXT_PUBLIC_API_TOKEN=")
            else line
            for line in lines
        )
        + "\n"
    )
    stop_apps()
    start_apps()
    print("Existing acceptance role tokens renewed for seven days.")


if __name__ == "__main__":
    actions = {
        "init": initialize,
        "supabase-start": supabase_start,
        "start": start_apps,
        "stop": stop_apps,
        "renew-roles": renew_roles,
        "check-isolation": lambda: print(
            "PASS"
            if business_snapshot()
            == json.loads((ROOT / "business-before.json").read_text())
            else "FAIL"
        ),
    }
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        raise SystemExit(
            "Usage: environment.py init|supabase-start|start|stop|renew-roles|check-isolation"
        )
    os.umask(0o077)
    actions[sys.argv[1]]()

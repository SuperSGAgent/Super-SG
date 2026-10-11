import json

import pytest
import rental_update as update


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    repo, root = tmp_path / "repo", tmp_path / "acceptance"
    root.mkdir()
    env = {
        "DATABASE_URL": "postgresql://fixture@127.0.0.1:55322/postgres",
        "ACQUISITION_STORAGE_URL": "http://127.0.0.1:55321",
        "LLM_VISION_MODEL": "qwen3-vl-plus",
    }
    (root / "backend-env.json").write_text(json.dumps(env))
    for name, value in {
        "ROOT": root,
        "REPO": repo,
        "BACKUP": root / "before",
        "MANIFEST": root / "before/manifest.json",
    }.items():
        monkeypatch.setattr(update, name, value)
    monkeypatch.setattr(update, "guard", lambda: None)
    calls = []
    monkeypatch.setattr(update, "stop_apps", lambda: calls.append("stop"))
    monkeypatch.setattr(update, "start_apps", lambda: calls.append("start"))
    for target, source in update.targets().items():
        file = repo / source
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("new")
        original = root / target
        if "rental_extraction.py" not in source:
            original.parent.mkdir(parents=True, exist_ok=True)
            original.write_text("old")
    return repo, root, calls


def test_apply_rollback_reapply_preserve_config_and_exact_baseline(runtime):
    _, root, calls = runtime
    env = (root / "backend-env.json").read_bytes()
    before = {target: update.digest(root / target) for target in update.targets()}
    update.main("apply")
    update.main("apply")
    assert calls == ["stop", "start"]
    update.main("rollback")
    update.main("rollback")
    assert {
        target: update.digest(root / target) for target in update.targets()
    } == before
    update.main("apply")
    assert (root / "backend-env.json").read_bytes() == env


@pytest.mark.parametrize("edit", ["runtime", "config", "backup"])
def test_unknown_changes_are_never_overwritten(runtime, edit):
    _, root, calls = runtime
    update.main("apply")
    target = next(iter(update.targets()))
    file = (
        root / target
        if edit == "runtime"
        else root / "backend-env.json"
        if edit == "config"
        else update.BACKUP / target
    )
    file.write_text(file.read_text() + " ")
    with pytest.raises(SystemExit):
        update.main("rollback")
    assert calls == ["stop", "start"]


def test_candidate_update_requires_rollback_first(runtime):
    repo, _, _ = runtime
    update.main("apply")
    (repo / update.SOURCES[0]).write_text("repaired")
    with pytest.raises(SystemExit, match="roll back"):
        update.main("apply")
    update.main("rollback")
    update.main("apply")
    assert len(json.loads(update.MANIFEST.read_text())["candidates"]) == 2


def test_business_target_is_rejected(runtime):
    _, root, calls = runtime
    env = json.loads((root / "backend-env.json").read_text())
    env["DATABASE_URL"] = "postgresql://fixture@127.0.0.1:54322/postgres"
    (root / "backend-env.json").write_text(json.dumps(env))
    with pytest.raises(AssertionError):
        update.main("apply")
    assert not calls and not update.MANIFEST.exists()

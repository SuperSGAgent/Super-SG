"""Verify source/config rollback without touching any running stack."""

import json

import pytest
import vision_update as update


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    repo, root = tmp_path / "repo", tmp_path / "acceptance"
    root.mkdir()
    env = {
        "DATABASE_URL": "postgresql://fixture@127.0.0.1:55322/postgres",
        "ACQUISITION_STORAGE_URL": "http://127.0.0.1:55321",
        "other": "preserve",
    }
    (root / "backend-env.json").write_text(json.dumps(env))
    monkeypatch.setattr(update, "ROOT", root)
    monkeypatch.setattr(update, "REPO", repo)
    monkeypatch.setattr(update, "BACKUP", root / "before")
    monkeypatch.setattr(update, "MANIFEST", root / "before/manifest.json")
    monkeypatch.setattr(update, "guard", lambda: None)
    calls = []
    monkeypatch.setattr(update, "stop_apps", lambda: calls.append("stop"))
    monkeypatch.setattr(update, "start_apps", lambda: calls.append("start"))
    for target, source in update.targets().items():
        file = repo / source
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("new")
        original = root / target
        if "media_analysis.py" not in source:
            original.parent.mkdir(parents=True, exist_ok=True)
            original.write_text("old")
    return root, env, calls


@pytest.mark.parametrize("explicit_model", [None, "prior-model"])
def test_apply_and_rollback_preserve_exact_prior_runtime(runtime, explicit_model):
    root, env, calls = runtime
    if explicit_model:
        env[update.MODEL_KEY] = explicit_model
        (root / "backend-env.json").write_text(json.dumps(env))
    before = {target: update.digest(root / target) for target in update.targets()}
    update.main("apply")
    assert json.loads((root / "backend-env.json").read_text()) == env | {
        update.MODEL_KEY: update.MODEL
    }
    update.main("apply")
    assert calls == ["stop", "start"]
    update.main("rollback")
    assert json.loads((root / "backend-env.json").read_text()) == env
    assert {
        target: update.digest(root / target) for target in update.targets()
    } == before
    update.main("rollback")
    assert calls == ["stop", "start", "stop", "start"]
    update.main("apply")
    assert (
        json.loads((root / "backend-env.json").read_text())[update.MODEL_KEY]
        == update.MODEL
    )


def test_rollback_refuses_to_overwrite_another_tools_runtime_edit(runtime):
    root, _, calls = runtime
    update.main("apply")
    target = next(iter(update.targets()))
    (root / target).write_text("another tool's edit")
    with pytest.raises(SystemExit, match="refusing to overwrite"):
        update.main("rollback")
    assert calls == ["stop", "start"]
    assert (root / target).read_text() == "another tool's edit"


def test_non_acceptance_database_refused_before_any_restart(runtime):
    root, env, calls = runtime
    env["DATABASE_URL"] = "postgresql://fixture@127.0.0.1:54322/postgres"
    (root / "backend-env.json").write_text(json.dumps(env))
    with pytest.raises(AssertionError):
        update.main("apply")
    assert not calls and not update.MANIFEST.exists()

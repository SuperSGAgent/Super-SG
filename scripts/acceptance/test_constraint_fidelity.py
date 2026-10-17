"""Pure guard tests: no processes, network, databases or credentials accessed."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "constraint_fidelity", Path(__file__).with_name("constraint_fidelity.py")
)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


def fixture(tmp_path):
    root, backup, source = [
        tmp_path / name for name in ("runtime", "backup", "candidate")
    ]
    files = {}
    for target, relative in helper.targets().items():
        for path, value in (
            (root / target, b"before"),
            (backup / target, b"before"),
            (source / relative, b"after"),
        ):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value)
        files[target] = {
            "before": helper.digest(root / target),
            "after": helper.digest(source / relative),
        }
    return root, backup, source, {"state": "before", "files": files}


def test_allowlist_never_contains_environment_bucket_worker_or_framework():
    for source in helper.SOURCES:
        assert source.startswith(("apps/api/src/", "apps/web/src/"))
        assert all(
            term not in source
            for term in (".env", "config.py", "acquisition/", ".ai/", "migration")
        )
    assert len(helper.targets()) == 15


@pytest.mark.parametrize("changed", ["runtime", "backup", "candidate", "allowlist"])
def test_drift_aborts_before_any_write(tmp_path, changed):
    root, backup, source, manifest = fixture(tmp_path)
    target, relative = next(iter(helper.targets().items()))
    if changed == "allowlist":
        manifest["files"]["outside"] = {}
    else:
        path = {
            "runtime": root / target,
            "backup": backup / target,
            "candidate": source / relative,
        }[changed]
        path.write_bytes(b"someone else's change")
    with pytest.raises(SystemExit):
        helper.check_files(root, backup, manifest, "after", source)


def test_checked_apply_and_rollback_preserve_exact_sources(tmp_path):
    root, backup, source, manifest = fixture(tmp_path)
    helper.check_files(root, backup, manifest, "after", source)
    for target, relative in helper.targets().items():
        (root / target).write_bytes((source / relative).read_bytes())
    manifest["state"] = "after"
    helper.check_files(root, backup, manifest, "before", source)


def test_symlink_escape_is_rejected(tmp_path):
    root, backup, source, manifest = fixture(tmp_path)
    target = next(iter(helper.targets()))
    (root / target).unlink()
    (root / target).symlink_to(backup / target)
    with pytest.raises(SystemExit, match="escaped"):
        helper.check_files(root, backup, manifest, "after", source)

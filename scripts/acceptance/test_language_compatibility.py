"""Follow-up journal guards, pure temporary files only."""

import language_compatibility as helper
import pytest


def test_followup_has_source_only_allowlist_and_separate_baseline():
    assert helper.BASELINE == "799e33e"
    assert helper.BACKUP != "spec036-before"
    assert len(helper.targets()) == 11
    assert all(
        source.startswith(("apps/api/src/", "apps/web/src/"))
        for source in helper.SOURCES
    )
    assert all(
        not any(
            term in source
            for term in (".env", "config.py", "acquisition/", "persistence/")
        )
        for source in helper.SOURCES
    )


@pytest.mark.parametrize("drift", [None, "runtime", "candidate", "backup", "allowlist"])
def test_followup_guards_missing_new_files_and_before_version(tmp_path, drift):
    root, backup, candidate = [
        tmp_path / name for name in ("runtime", "backup", "candidate")
    ]
    files = {}
    for index, (target, source) in enumerate(helper.targets().items()):
        if index != 0:  # New module did not exist before this repair.
            for path in (root / target, backup / target):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("before")
        path = candidate / source
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("after")
        files[target] = {
            "before": helper.guarded.digest(backup / target),
            "after": helper.guarded.digest(path),
        }
    manifest = {"state": "before", "files": files}
    target, source = list(helper.targets().items())[1]
    if drift == "allowlist":
        files["app/apps/api/.env"] = {"before": None, "after": None}
    elif drift:
        path = {
            "runtime": root / target,
            "backup": backup / target,
            "candidate": candidate / source,
        }[drift]
        path.write_text("drift")
    if drift:
        with pytest.raises(SystemExit):
            helper.guarded.check_files(
                root, backup, manifest, "after", candidate, helper.targets()
            )
    else:
        helper.guarded.check_files(
            root, backup, manifest, "after", candidate, helper.targets()
        )

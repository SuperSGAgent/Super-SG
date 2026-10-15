import json
from types import SimpleNamespace
from uuid import uuid4

import advisor_policy as policy
import pytest


def test_allowlist_contains_only_product_sources_and_both_frontends():
    targets = policy.targets()
    assert all(".." not in p and not p.endswith(".env") for p in targets)
    assert (
        targets["admin-web/src/lib/search-api.ts"] == "apps/web/src/lib/search-api.ts"
    )
    assert not any("acquisition/" in p or "supabase" in p for p in targets)
    assert policy.BASELINE == "adafb8e988c97ca5ee90badf2647ca4571dc6aa8"


def test_exclusions_require_registered_fixture_uuid(tmp_path):
    path = tmp_path / "spec036-fixtures.json"
    source = str(uuid4())
    path.write_text(json.dumps({"status": "retained", "source_id": source}))
    assert policy.exclusions(SimpleNamespace(ROOT=tmp_path)) == source
    path.write_text(json.dumps({"status": "prepared", "source_id": source}))
    with pytest.raises(SystemExit):
        policy.exclusions(SimpleNamespace(ROOT=tmp_path))
    path.write_text(json.dumps({"status": "retained", "source_id": "untrusted SQL"}))
    with pytest.raises(ValueError):
        policy.exclusions(SimpleNamespace(ROOT=tmp_path))

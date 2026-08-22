import importlib.util
from pathlib import Path


def test_initial_revision_defends_history_and_has_downgrade_guard() -> None:
    revision_path = (
        Path(__file__).parents[1]
        / "alembic"
        / "versions"
        / "20260822_0001_listing_foundation.py"
    )
    source = revision_path.read_text()
    assert "BEFORE UPDATE OR DELETE ON listing_observations" in source
    assert "refusing to downgrade non-empty listing observation history" in source
    assert "ON DELETE RESTRICT" not in source  # expressed through Alembic FK options

    spec = importlib.util.spec_from_file_location("initial_revision", revision_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "20260822_0001"


def test_normalization_revision_persists_only_approved_metadata() -> None:
    revision_path = (
        Path(__file__).parents[1]
        / "alembic"
        / "versions"
        / "20260823_0002_listing_normalization.py"
    )
    source = revision_path.read_text()
    assert 'down_revision: str | None = "20260822_0001"' in source
    assert "normalization_rule_set_version" in source
    assert "normalization_metadata" in source
    assert "raw_payload" not in source
    assert "refusing to discard normalization provenance" in source

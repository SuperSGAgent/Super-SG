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

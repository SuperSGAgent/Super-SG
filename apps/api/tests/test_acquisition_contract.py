from pathlib import Path

from api.acquisition.domain import AcquisitionError
from api.acquisition.service import failure_status


def test_fail_closed_statuses() -> None:
    assert failure_status(AcquisitionError("ADAPTER.REQUIRED_FIELD_MISSING", "drift")) == "paused"
    assert failure_status(AcquisitionError("TRANSPORT.FAILED", "network", retryable=True)) == "retryable"
    assert failure_status(AcquisitionError("MEDIA.INVALID_TYPE", "bad")) == "failed"


def test_migration_encodes_staging_isolation_history_and_safe_claiming() -> None:
    migration = Path(__file__).parents[1] / "alembic" / "versions" / "20260907_0005_acquisition_staging.py"
    source = migration.read_text()
    assert 'down_revision: str | None = "20260826_0004"' in source
    assert "FOR UPDATE SKIP LOCKED" not in source  # worker persistence owns claiming
    assert "prevent_acquisition_history_mutation" in source
    assert "REVOKE ALL ON TABLE" in source
    assert "properties" not in source
    assert "listing_observations" not in source
    assert '"listing_media"' in source


def test_repository_claim_is_skip_locked_and_revision_is_idempotent() -> None:
    repository = (Path(__file__).parents[1] / "src" / "api" / "acquisition" / "repository.py").read_text()
    assert "FOR UPDATE SKIP LOCKED" in repository
    assert "ON CONFLICT (item_id,raw_sha256,parser_version) DO NOTHING" in repository
    assert "lease_expires_at >= :now" in repository

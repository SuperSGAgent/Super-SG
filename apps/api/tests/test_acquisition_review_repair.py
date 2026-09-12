"""Regressions for the substantive SPEC-014 review findings."""

from pathlib import Path

import pytest
from fastapi import HTTPException

from api.acquisition.routes import authorize_acquisition_read
from api.security.auth import AuthenticatedPrincipal

API_ROOT = Path(__file__).parents[1]


def _source(relative: str) -> str:
    return (API_ROOT / relative).read_text()


def test_worker_claim_and_processing_use_separate_transactions() -> None:
    worker = _source("src/api/acquisition/worker.py")
    runner = _source("src/api/acquisition/service.py")
    assert worker.index("with SessionFactory.begin()") < worker.index("with SessionFactory()")
    assert "repository.commit()" in runner
    assert "repository.rollback()" in runner


def test_two_comparable_omissions_use_overlap_and_soft_downlist() -> None:
    repository = _source("src/api/acquisition/repository.py")
    assert "prior.source_snapshot=current.source_snapshot" in repository
    assert "prior.parameters=current.parameters" in repository
    assert "item.consecutive_missing_runs+1 >= 2" in repository
    assert "suspected_unavailable" in repository
    omission_method = repository.split("def _record_comparable_run_omissions", 1)[1].split("\n    def ", 1)[0]
    assert "overlapping_source_publication_range" in omission_method
    assert "publication_status='archived'" in omission_method
    assert "status='unavailable'" in omission_method
    assert "INSERT INTO listing_observations" in omission_method


def test_review_projection_contains_evidence_media_and_duplicate_hints() -> None:
    repository = _source("src/api/acquisition/repository.py")
    for field in (
        "raw_bucket",
        "raw_path",
        "raw_sha256",
        "parser_version",
        "material_diff",
        "duplicate_hints",
    ):
        assert field in repository


def test_acquirer_and_reviewer_can_read_but_unrelated_principal_cannot(monkeypatch) -> None:
    monkeypatch.setattr("api.acquisition.routes.settings.LISTING_ACQUIRE_PERMISSION", "listing:acquire")
    monkeypatch.setattr("api.acquisition.routes.settings.LISTING_REVIEW_PERMISSION", "listing:review")
    for permission in ("listing:acquire", "listing:review"):
        principal = AuthenticatedPrincipal(permission, {"permissions": [permission]})
        assert authorize_acquisition_read(principal) is principal
    with pytest.raises(HTTPException) as denied:
        authorize_acquisition_read(AuthenticatedPrincipal("renter", {"permissions": []}))
    assert denied.value.status_code == 403


def test_staged_media_identity_is_revision_local_and_core_media_is_persisted() -> None:
    migration = _source("alembic/versions/20260907_0005_acquisition_staging.py")
    listings = _source("src/api/services/listings.py")
    persistence = _source("src/api/persistence/repositories.py")
    assert "uq_acquisition_media_object" not in migration
    assert '"listing_media"' in migration
    assert "INSERT INTO listing_media" in persistence
    assert "ListingRepository(session).add_media" in listings


def test_promotion_carries_immutable_raw_evidence_into_core_observation() -> None:
    promotion = _source("src/api/acquisition/service.py")
    normalization = _source("src/api/services/normalization.py")
    for field in (
        "raw_storage_bucket",
        "raw_storage_path",
        "raw_content_sha256",
        "raw_content_type",
        "raw_byte_size",
    ):
        assert field in promotion
    assert "**(evidence or {})" in normalization

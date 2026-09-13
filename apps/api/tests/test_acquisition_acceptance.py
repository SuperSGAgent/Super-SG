"""Frozen, offline acceptance matrix for SPEC-014 acquisition.

The matrix deliberately uses saved portal fixtures and in-memory boundaries.  Live
portal availability, Supabase, and an AI provider are not acceptance dependencies.
"""

from __future__ import annotations

import hashlib
import io
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException
from PIL import Image
from pydantic import ValidationError

from api.acquisition.adapters.shichengzufang import ShichengzufangAdapter
from api.acquisition.domain import (
    AcquisitionError,
    ClaimedJob,
    FetchResponse,
    JobParameters,
    SourceSnapshot,
    StoredObject,
)
from api.acquisition.executors import HttpExecutor
from api.acquisition.schemas import BulkApproveCommand, BulkRejectCommand, RejectCommand
from api.acquisition.service import (
    AcquisitionRunner,
    acquisition_listing_type,
    failure_status,
)
from api.security.auth import (
    AuthenticatedPrincipal,
    authorize_listing_acquisition,
    authorize_listing_review,
)

FROZEN_SEMANTIC_INPUT = "6228f42bd69673b67818fc14af8780ff6969fbe767ca04dd90dcd98052afc15c"
FIXTURES = Path(__file__).parent / "fixtures" / "acquisition"
API_ROOT = Path(__file__).parents[1]
REPOSITORY_ROOT = API_ROOT.parents[1]

# Every frozen identifier points to at least one executable acceptance below.
ACCEPTANCE_MATRIX = {
    "INV-001": "test_staging_schema_and_promotion_boundary_are_isolated",
    "INV-002": "test_acquisition_routes_are_admin_only_and_public_contracts_are_separate",
    "INV-003": "test_split_administrator_permissions",
    "INV-004": "test_job_snapshot_is_immutable_allowlisted_and_bounded",
    "INV-005": "test_durable_claim_checkpoint_and_history_contract",
    "INV-006": "test_adapter_executor_contracts_remain_separate",
    "INV-007": "test_offline_fixture_workflow_preserves_evidence_media_and_contact_separation",
    "INV-008": "test_deterministic_required_fields_fail_closed",
    "INV-009": "test_staging_media_contract_uses_object_storage_metadata",
    "INV-010": "test_item_level_review_is_audited_and_bulk_is_bounded",
    "INV-011": "test_revision_and_disappearance_safety_is_encoded",
    "INV-012": "test_offline_fixture_workflow_preserves_evidence_media_and_contact_separation",
    "INV-013": "test_no_forbidden_infrastructure_or_public_route_coupling",
    "INV-014": "test_transport_and_adapter_fail_closed",
    "SCN-001": "test_offline_fixture_workflow_preserves_evidence_media_and_contact_separation",
    "SCN-002": "test_offline_fixture_workflow_preserves_evidence_media_and_contact_separation",
    "SCN-003": "test_staging_schema_and_promotion_boundary_are_isolated",
    "SCN-004": "test_item_level_review_is_audited_and_bulk_is_bounded",
    "SCN-005": "test_item_level_review_is_audited_and_bulk_is_bounded",
    "SCN-006": "test_durable_claim_checkpoint_and_history_contract",
    "SCN-007": "test_revision_and_disappearance_safety_is_encoded",
    "SCN-008": "test_revision_and_disappearance_safety_is_encoded",
    "SCN-009": "test_worker_resume_skips_checkpointed_urls",
    "SCN-010": "test_transport_and_adapter_fail_closed",
    "SCN-011": "test_split_administrator_permissions",
    "SCN-012": "test_acquisition_routes_are_admin_only_and_public_contracts_are_separate",
}


def _source(relative: str) -> str:
    return (API_ROOT / relative).read_text()


def _snapshot() -> SourceSnapshot:
    return SourceSnapshot(
        adapter_version="1.1.0",
        parser_version="shichengzufang-html-v2",
        start_url="https://www.shichengzufang.com/rentals",
    )


def _job(*, checkpoint: dict | None = None) -> ClaimedJob:
    now = datetime.now(UTC)
    return ClaimedJob(
        id="job-1",
        source_id="source-1",
        snapshot=_snapshot(),
        parameters=JobParameters(item_limit=2, page_limit=1, request_interval_ms=250),
        checkpoint=checkpoint or {},
        lease_owner="worker-1",
        lease_expires_at=now + timedelta(minutes=1),
    )


class _FixtureExecutor:
    def __init__(self) -> None:
        self.urls: list[str] = []

    def fetch(self, url: str) -> FetchResponse:
        self.urls.append(url)
        if url.endswith("/rentals"):
            body = (FIXTURES / "shichengzufang_discovery.html").read_bytes()
            content_type = "text/html"
        elif url.endswith(".html"):
            body = (FIXTURES / "shichengzufang_detail.html").read_bytes()
            content_type = "text/html"
        else:
            image = Image.new(
                "RGB", (640, 480), "blue" if url.endswith(".jpg") else "green"
            )
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG")
            body = buffer.getvalue()
            content_type = "image/jpeg"
        return FetchResponse(url, 200, body, content_type)


class _MemoryStorage:
    def __init__(self) -> None:
        self.objects: list[StoredObject] = []

    def put(self, *, bucket: str, path: str, content: bytes, content_type: str) -> StoredObject:
        stored = StoredObject(bucket, path, hashlib.sha256(content).hexdigest(), len(content), content_type)
        self.objects.append(stored)
        return stored


class _MemoryRepository:
    def __init__(self) -> None:
        self.accepted: list[dict] = []
        self.checkpoints: list[dict] = []
        self.events: list[tuple[str, dict]] = []
        self.transitioned: str | None = None
        self.commits = 0

    def latest_payload(self, _source_id: str, _external_id: str):
        return None

    def accept_revision(self, **values):
        self.accepted.append(values)
        return "item-1", True

    def heartbeat(self, _job_id: str, _worker_id: str, _lease_seconds: int, checkpoint: dict) -> bool:
        self.checkpoints.append(checkpoint)
        return True

    def add_event(self, _job_id: str, event_type: str, payload: dict) -> None:
        self.events.append((event_type, payload))

    def transition(self, _job_id: str, _worker_id: str, status: str) -> None:
        self.transitioned = status

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        pass


def test_frozen_matrix_is_complete_and_pinned() -> None:
    expected = {f"INV-{number:03}" for number in range(1, 15)} | {
        f"SCN-{number:03}" for number in range(1, 13)
    }
    assert len(FROZEN_SEMANTIC_INPUT) == 64
    assert set(ACCEPTANCE_MATRIX) == expected
    assert all(name.startswith("test_") for name in ACCEPTANCE_MATRIX.values())
    assert all(name in globals() for name in ACCEPTANCE_MATRIX.values())


def test_job_snapshot_is_immutable_allowlisted_and_bounded() -> None:
    snapshot = _snapshot()
    with pytest.raises(ValidationError):
        snapshot.start_url = "https://example.com"
    with pytest.raises(ValidationError):
        SourceSnapshot(
            adapter_version="1.1.0",
            parser_version="shichengzufang-html-v2",
            start_url="https://evil.example/rentals",
        )
    for values in ((0, 1, 250), (501, 1, 250), (1, 51, 250), (1, 1, 249)):
        with pytest.raises(ValidationError):
            JobParameters(item_limit=values[0], page_limit=values[1], request_interval_ms=values[2])


def test_offline_fixture_workflow_preserves_evidence_media_and_contact_separation() -> None:
    repository, executor, storage = _MemoryRepository(), _FixtureExecutor(), _MemoryStorage()
    AcquisitionRunner(repository, ShichengzufangAdapter(), executor, storage, bucket="acquisition-staging", lease_seconds=60, sleep=lambda _seconds: None).execute(_job())

    assert repository.transitioned == "completed"
    assert len(repository.accepted) == 1
    accepted = repository.accepted[0]
    assert accepted["external_id"] == "SG-1001"
    assert accepted["raw"].path.startswith("raw/")
    assert accepted["parser_version"] == "shichengzufang-html-v2"
    assert accepted["contact_payload"]["phone"] == "+65 8123 4567"
    assert "+65 8123 4567" not in str(accepted["parsed_payload"])
    assert len(accepted["media"]) == 2
    assert all(item.bucket == "acquisition-staging" for item in storage.objects)
    assert repository.checkpoints[-1]["media_kept_count"] == 2
    assert repository.checkpoints[-1]["media_filtered_count"] == 0


def test_worker_resume_skips_checkpointed_urls() -> None:
    repository, executor, storage = _MemoryRepository(), _FixtureExecutor(), _MemoryStorage()
    checkpoint = {
        "processed_urls": ["https://www.shichengzufang.com/house/SG-1001.html"],
        "page_count": 0,
        "item_count": 1,
        "next_page_url": "https://www.shichengzufang.com/rentals",
    }
    AcquisitionRunner(repository, ShichengzufangAdapter(), executor, storage, bucket="acquisition-staging", lease_seconds=60, sleep=lambda _seconds: None).execute(_job(checkpoint=checkpoint))
    assert executor.urls == ["https://www.shichengzufang.com/rentals"]
    assert repository.accepted == []
    assert repository.transitioned == "completed"


def test_split_administrator_permissions(monkeypatch) -> None:
    monkeypatch.setattr("api.security.auth.settings.LISTING_ACQUIRE_PERMISSION", "listing:acquire")
    monkeypatch.setattr("api.security.auth.settings.LISTING_REVIEW_PERMISSION", "listing:review")
    acquirer = AuthenticatedPrincipal("acquirer", {"permissions": ["listing:acquire"]})
    reviewer = AuthenticatedPrincipal("reviewer", {"permissions": ["listing:review"]})
    assert authorize_listing_acquisition(acquirer) is acquirer
    assert authorize_listing_review(reviewer) is reviewer
    with pytest.raises(HTTPException) as acquire_denied:
        authorize_listing_acquisition(reviewer)
    with pytest.raises(HTTPException) as review_denied:
        authorize_listing_review(acquirer)
    assert acquire_denied.value.status_code == review_denied.value.status_code == 403


def test_transport_and_adapter_fail_closed() -> None:
    for status in (401, 403, 407, 429):
        client = httpx.Client(transport=httpx.MockTransport(lambda request, code=status: httpx.Response(code, request=request)))
        with client, pytest.raises(AcquisitionError) as error:
            HttpExecutor(client=client).fetch("https://www.shichengzufang.com/rentals")
        assert error.value.code == "TRANSPORT.AUTH_OR_VERIFICATION"
        assert failure_status(error.value) == "paused"
    with pytest.raises(AcquisitionError) as drift:
        ShichengzufangAdapter().extract("<html>drift</html>", "https://www.shichengzufang.com/house/SG-1001.html")
    assert drift.value.code == "ADAPTER.REQUIRED_FIELD_MISSING"
    assert failure_status(drift.value) == "paused"


def test_staging_schema_and_promotion_boundary_are_isolated() -> None:
    migration = _source("alembic/versions/20260907_0005_acquisition_staging.py")
    runner = _source("src/api/acquisition/service.py")
    assert "properties" not in migration and "listing_observations" not in migration
    assert "normalize_single_listing" in runner and "promote_listing_media" in runner
    assert "class PromotionService" in runner


def test_acquisition_routes_are_admin_only_and_public_contracts_are_separate() -> None:
    routes = _source("src/api/acquisition/routes.py")
    assert "_principal: Acquirer" in routes
    assert "principal: Reviewer" in routes
    for relative in (
        "src/api/routes/listing_search.py",
        "src/api/routes/listing_conversation.py",
        "src/api/routes/shortlist.py",
    ):
        public_source = _source(relative)
        assert "acquisition_" not in public_source
        assert "contact_payload" not in public_source


def test_durable_claim_checkpoint_and_history_contract() -> None:
    repository = _source("src/api/acquisition/repository.py")
    migration = _source("alembic/versions/20260907_0005_acquisition_staging.py")
    assert "FOR UPDATE SKIP LOCKED" in repository
    assert "lease_expires_at >= :now" in repository
    assert "ON CONFLICT (item_id,raw_sha256,parser_version) DO NOTHING" in repository
    assert "prevent_acquisition_history_mutation" in migration


def test_adapter_executor_contracts_remain_separate() -> None:
    adapter_contract = _source("src/api/acquisition/adapters/base.py")
    executor_contract = _source("src/api/acquisition/executors.py")
    assert "class SiteAdapter(Protocol)" in adapter_contract
    assert "class Executor(Protocol)" in executor_contract
    assert "class BrowserExecutor(Protocol)" in executor_contract


def test_deterministic_required_fields_fail_closed() -> None:
    adapter = _source("src/api/acquisition/adapters/shichengzufang.py")
    assert "AI" not in adapter
    with pytest.raises(AcquisitionError, match="required identity selector missing"):
        ShichengzufangAdapter().extract("<html></html>", "https://www.shichengzufang.com/house/SG-1001.html")


def test_room_listing_classification_uses_explicit_source_language() -> None:
    assert acquisition_listing_type({"title": "大巴窑地铁站对面两个空调单间"}) == "room"
    assert acquisition_listing_type({"room_type": "Common room"}) == "room"
    assert acquisition_listing_type({"title": "五房式组屋整套出租"}) == "whole_unit"


def test_staging_media_contract_uses_object_storage_metadata() -> None:
    migration = _source("alembic/versions/20260907_0005_acquisition_staging.py")
    for column in ("object_path", "sha256", "byte_size", "mime_type", "retention_state"):
        assert f'"{column}"' in migration
    assert "LargeBinary" not in migration and "BYTEA" not in migration
    storage_config = (REPOSITORY_ROOT / "supabase" / "config.toml").read_text()
    assert "[storage.buckets.acquisition-staging]" in storage_config
    assert "public = false" in storage_config


def test_item_level_review_is_audited_and_bulk_is_bounded() -> None:
    command = BulkApproveCommand(item_ids=[str(number) for number in range(500)])
    assert len(command.item_ids) == 500
    with pytest.raises(ValidationError):
        BulkApproveCommand(item_ids=[str(number) for number in range(501)])
    rejects = BulkRejectCommand(item_ids=["a", "b"], items=[RejectCommand(reason="duplicate"), RejectCommand(reason="stale")])
    assert len(rejects.pairs()) == 2
    routes = _source("src/api/acquisition/routes.py")
    assert "begin_nested" in routes
    assert "record_import_failure" in routes
    assert "reviewer_subject" in _source("alembic/versions/20260907_0005_acquisition_staging.py")


def test_revision_and_disappearance_safety_is_encoded() -> None:
    domain = _source("src/api/acquisition/domain.py")
    repository = _source("src/api/acquisition/repository.py")
    migration = _source("alembic/versions/20260907_0005_acquisition_staging.py")
    assert "MATERIAL_FIELDS" in domain and "material_diff" in domain
    assert "consecutive_missing_runs" in migration
    assert "suspected_unavailable" in repository
    assert "review_status=CASE WHEN CAST(:material AS boolean)" in repository


def test_no_forbidden_infrastructure_or_public_route_coupling() -> None:
    acquisition = "\n".join(path.read_text() for path in (API_ROOT / "src/api/acquisition").rglob("*.py"))
    lowered = acquisition.lower()
    for forbidden in ("redis", "celery", "kafka", "captcha bypass", "proxy rotation"):
        assert forbidden not in lowered

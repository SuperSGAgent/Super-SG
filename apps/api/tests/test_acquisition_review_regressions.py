"""Candidate-bound regressions for the six findings against candidate 51dffb3."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from inspect import getsource
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi import HTTPException

from api.acquisition import routes, service, worker
from api.acquisition.domain import ClaimedJob, JobParameters, SourceSnapshot
from api.acquisition.repository import AcquisitionRepository
from api.acquisition.routes import authorize_acquisition_read
from api.acquisition.service import PromotionService
from api.acquisition.storage import SupabaseObjectStorage
from api.domain.normalization import OverallOutcome
from api.persistence.repositories import ListingRepository
from api.security.auth import AuthenticatedPrincipal

REJECTED_CANDIDATE_SHA = "51dffb3886258805aa2edb4cfa6fb564afdf8887"
FROZEN_SEMANTIC_INPUT = (
    "6228f42bd69673b67818fc14af8780ff6969fbe767ca04dd90dcd98052afc15c"
)

# Stable QA references, not a second product contract.
REGRESSION_MATRIX = {
    "FND-001": {
        "finding": "claim transaction enclosed processing and checkpoints were not durable",
        "covers": ("INV-005", "INV-014", "SCN-009"),
        "test": "test_claim_transaction_closes_before_processing_transaction",
    },
    "FND-002": {
        "finding": "two comparable omissions did not create suspected-unavailable review work",
        "covers": ("INV-011", "SCN-008"),
        "test": "test_two_comparable_omissions_are_recorded_without_core_write",
    },
    "FND-003": {
        "finding": "review projection omitted evidence, staged media, and duplicate hints",
        "covers": ("INV-007", "INV-009", "SCN-003", "SCN-007"),
        "test": "test_review_projection_returns_evidence_media_and_duplicate_hints",
    },
    "FND-004": {
        "finding": "review-only administrators could not read review evidence",
        "covers": ("INV-002", "INV-003", "SCN-011"),
        "test": "test_acquirer_and_reviewer_have_read_access_but_renter_does_not",
    },
    "FND-005": {
        "finding": "staged media identity collided and approved media was not canonical",
        "covers": ("INV-009", "INV-010", "SCN-003", "SCN-006"),
        "test": "test_core_media_promotion_is_idempotent_per_listing_position",
    },
    "FND-006": {
        "finding": "promotion did not retain immutable raw evidence in the core observation",
        "covers": ("INV-001", "INV-007", "INV-010", "SCN-003"),
        "test": "test_promotion_passes_raw_evidence_before_media_and_audit",
    },
}


def test_regression_matrix_is_complete_and_candidate_bound() -> None:
    assert len(REJECTED_CANDIDATE_SHA) == 40
    assert len(FROZEN_SEMANTIC_INPUT) == 64
    assert set(REGRESSION_MATRIX) == {f"FND-{number:03}" for number in range(1, 7)}
    assert all(entry["test"] in globals() for entry in REGRESSION_MATRIX.values())
    covered = {
        value for entry in REGRESSION_MATRIX.values() for value in entry["covers"]
    }
    assert {
        "INV-001",
        "INV-002",
        "INV-003",
        "INV-005",
        "INV-007",
        "INV-009",
        "INV-010",
        "INV-011",
        "INV-014",
    } <= covered


def test_optional_revision_parameters_are_explicitly_typed_for_postgres() -> None:
    repository_source = getsource(AcquisitionRepository)
    assert repository_source.count("CAST(:revision AS uuid) IS NULL") >= 2


def _claimed_job() -> ClaimedJob:
    now = datetime.now(UTC)
    return ClaimedJob(
        id="job-1",
        source_id="source-1",
        snapshot=SourceSnapshot(
            adapter_version="1.1.0",
            parser_version="shichengzufang-html-v6",
            start_url="https://www.shichengzufang.com/rentals",
        ),
        parameters=JobParameters(item_limit=1, page_limit=1, request_interval_ms=250),
        checkpoint={},
        lease_owner="worker-1",
        lease_expires_at=now + timedelta(minutes=1),
    )


def test_claim_transaction_closes_before_processing_transaction(monkeypatch) -> None:
    events: list[str] = []
    claimed = _claimed_job()

    class Context:
        def __init__(self, label: str) -> None:
            self.label = label
            self.session = SimpleNamespace(label=label)

        def __enter__(self):
            events.append(f"{self.label}.enter")
            return self.session

        def __exit__(self, *_args):
            events.append(f"{self.label}.exit")

    class Sessions:
        @staticmethod
        def begin():
            return Context("claim")

        def __call__(self):
            return Context("process")

    class Repository:
        def __init__(self, session) -> None:
            self.session = session

        def claim_job(self, **_values):
            events.append("claimed")
            return claimed

    class Runner:
        def __init__(self, repository, *_args, **_kwargs) -> None:
            assert repository.session.label == "process"

        def execute(self, job) -> None:
            assert job is claimed
            events.append("executed")

    monkeypatch.setattr(worker, "SessionFactory", Sessions())
    monkeypatch.setattr(worker, "AcquisitionRepository", Repository)
    monkeypatch.setattr(worker, "AcquisitionRunner", Runner)
    monkeypatch.setattr(worker, "network_adapter_for", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(worker, "HttpExecutor", lambda: object())
    monkeypatch.setattr(worker, "SupabaseObjectStorage", lambda *_args: object())

    assert worker.run_once() is True
    assert events == [
        "claim.enter",
        "claimed",
        "claim.exit",
        "process.enter",
        "executed",
        "process.exit",
    ]


def test_worker_waits_and_keeps_polling_when_queue_is_empty(monkeypatch) -> None:
    events: list[object] = []

    monkeypatch.setattr(worker.settings, "ACQUISITION_POLL_SECONDS", 0.25)
    monkeypatch.setattr(
        worker,
        "heartbeat_if_due",
        lambda **kwargs: events.append(("heartbeat", kwargs["service_name"])) or True,
    )
    monkeypatch.setattr(
        worker,
        "run_workflow_once",
        lambda **kwargs: (
            events.append(("workflow.poll", kwargs.get("tool_names"))) or False
        ),
    )
    monkeypatch.setattr(worker, "run_once", lambda: events.append("poll") or False)
    monkeypatch.setattr(
        worker, "purge_guest_tasks_once", lambda: events.append("guest.cleanup") or 0
    )

    def stop_after_wait(seconds: float) -> None:
        events.append(seconds)
        raise RuntimeError("stop test loop")

    monkeypatch.setattr(worker.time, "sleep", stop_after_wait)
    with pytest.raises(RuntimeError, match="stop test loop"):
        worker.run()
    assert events == [
        ("heartbeat", "acquisition_worker"),
        (
            "workflow.poll",
            {"preferences.snapshot", "listings.enrich_amenities"},
        ),
        "guest.cleanup",
        "poll",
        0.25,
    ]


class _Rows:
    def __init__(self, rows=(), *, rowcount: int = 0) -> None:
        self.rows = rows
        self.rowcount = rowcount

    def mappings(self):
        return self

    def __iter__(self):
        return iter(self.rows)


class _CapturingSession:
    def __init__(self, results) -> None:
        self.results = iter(results)
        self.statements: list[str] = []
        self.parameters: list[dict | None] = []

    def execute(self, statement, _parameters=None):
        self.statements.append(str(statement))
        self.parameters.append(_parameters)
        return next(self.results)


def test_two_comparable_omissions_are_recorded_without_core_write() -> None:
    session = _CapturingSession(
        [
            _Rows([{"core_listing_id": "listing-1", "missing_runs": 2}]),
            _Rows(rowcount=1),
            _Rows(),
        ]
    )
    AcquisitionRepository(session)._record_comparable_run_omissions("job-1")
    omission_sql = session.statements[0]
    assert "prior.source_snapshot=current.source_snapshot" in omission_sql
    assert "prior.parameters=current.parameters" in omission_sql
    assert "current_range" in omission_sql
    assert "prior_range" in omission_sql
    assert "overlap" in omission_sql
    assert "item.consecutive_missing_runs+1 >= 2" in omission_sql
    assert "suspected_unavailable" in omission_sql
    assert "confirmed_unavailable" in omission_sql
    assert "UPDATE listings" in session.statements[1]
    assert "INSERT INTO listing_observations" in session.statements[1]
    assert "status='unavailable'" in session.statements[1]
    assert "publication_status='archived'" in session.statements[1]
    assert session.parameters[2]["type"] == "items.omitted"
    assert '"downlisted_count": 1' in session.parameters[2]["payload"]


def test_review_projection_returns_evidence_media_and_duplicate_hints() -> None:
    projected = {
        "raw_bucket": "acquisition-staging",
        "raw_path": "raw/evidence.html",
        "raw_sha256": "a" * 64,
        "parser_version": "shichengzufang-html-v6",
        "material_diff": {"asking_rent": {"before": 4000, "after": 4200}},
        "media": [{"position": 0, "status": "staged"}],
        "duplicate_hints": [{"listing_id": "listing-1", "kind": "source_external_id"}],
    }
    session = _CapturingSession([_Rows([projected])])
    assert AcquisitionRepository(session).list_items(status="pending_review") == [
        projected
    ]
    query = session.statements[0]
    for field in (
        "raw_bucket",
        "raw_path",
        "raw_sha256",
        "parser_version",
        "material_diff",
    ):
        assert field in query
    assert "acquisition_media" in query
    assert "source_external_id" in query
    assert "CAST(:status AS text) IS NULL" in query
    assert "already_in_database" in query
    assert "awaiting_approval" in query
    assert "previously_captured" in query
    assert "first_seen_in_job" in query
    assert "capture_status" in query
    assert "review_eligible" in query
    assert "high_similarity_duplicate" in query
    assert "r.source_published_at ASC NULLS LAST" in query
    assert "r.observed_at ASC" in query


def test_existing_listing_material_change_remains_reviewable() -> None:
    session = _CapturingSession([_Rows([])])
    AcquisitionRepository(session).list_items(status="pending_review")
    query = session.statements[0]

    assert "THEN 'update_pending'" in query
    assert "THEN 'database_update_pending'" in query
    assert "OR i.review_reason='material_change'" in query


def test_exact_existing_listing_is_not_silently_approved_when_material() -> None:
    candidates = _Rows(
        [
            {
                "listing_id": "00000000-0000-0000-0000-000000000001",
                "external_listing_id": "192680",
                "address": "483 Choa Chu Kang Avenue 5",
                "title": "Room",
                "description": "Description",
                "asking_rent": 500,
                "bedrooms": None,
                "image_hashes": [],
            }
        ]
    )
    session = _CapturingSession([candidates, _Rows()])
    AcquisitionRepository(session)._record_similarity_match(
        item_id="00000000-0000-0000-0000-000000000002",
        revision_id="00000000-0000-0000-0000-000000000003",
        source_id="00000000-0000-0000-0000-000000000004",
        external_id="192680",
        payload={},
        image_hashes=set(),
        material_change=True,
    )

    update_sql = session.statements[1]
    assert "WHEN :resolution='auto_update' AND CAST(:material AS boolean)" in update_sql
    assert "THEN 'pending_review'" in update_sql
    assert "THEN 'material_change'" in update_sql
    assert session.parameters[1]["material"] is True


def test_unchanged_exact_existing_listing_stays_read_only() -> None:
    candidates = _Rows(
        [
            {
                "listing_id": "00000000-0000-0000-0000-000000000001",
                "external_listing_id": "192680",
                "address": None,
                "title": None,
                "description": None,
                "asking_rent": None,
                "bedrooms": None,
                "image_hashes": [],
            }
        ]
    )
    session = _CapturingSession([candidates, _Rows()])
    AcquisitionRepository(session)._record_similarity_match(
        item_id="00000000-0000-0000-0000-000000000002",
        revision_id="00000000-0000-0000-0000-000000000003",
        source_id="00000000-0000-0000-0000-000000000004",
        external_id="192680",
        payload={},
        image_hashes=set(),
        material_change=False,
    )

    assert session.parameters[1]["material"] is False
    assert "WHEN :resolution='auto_update' THEN 'approved'" in session.statements[1]


def test_job_result_projection_includes_accepted_and_unchanged_items() -> None:
    session = _CapturingSession([_Rows([])])
    AcquisitionRepository(session).list_items(job_id="job-1")

    query = session.statements[0]
    assert "acquisition_job_events" in query
    assert "job.source_id=i.source_id" in query
    assert "item.accepted" in query
    assert "item.unchanged" in query
    assert "selected_job.created_at" in query
    assert session.parameters[0]["job_id"] == "job-1"


def test_acquirer_and_reviewer_have_read_access_but_renter_does_not(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "api.acquisition.routes.settings.LISTING_ACQUIRE_PERMISSION", "listing:acquire"
    )
    monkeypatch.setattr(
        "api.acquisition.routes.settings.LISTING_REVIEW_PERMISSION", "listing:review"
    )
    for permission in ("listing:acquire", "listing:review"):
        principal = AuthenticatedPrincipal(permission, {"permissions": [permission]})
        assert authorize_acquisition_read(principal) is principal
    with pytest.raises(HTTPException) as denied:
        authorize_acquisition_read(
            AuthenticatedPrincipal("renter", {"permissions": []})
        )
    assert denied.value.status_code == 403


def test_review_items_return_identity_without_persistable_signed_urls(monkeypatch) -> None:
    item = {
        "id": "item-1",
        "media": [
            {
                "id": "media-1",
                "bucket": "acquisition-staging",
                "object_path": "media/example image.avif",
            }
        ],
    }

    class Repository:
        def list_items(self, **_values):
            return [item]

    class Storage:
        def __init__(self, *_values):
            pass

        def create_signed_url(self, *, bucket, path):
            assert bucket == "acquisition-staging"
            assert path == "media/example image.avif"
            return "https://storage.example/signed-preview"

    monkeypatch.setattr(routes, "SupabaseObjectStorage", Storage)
    result = routes.list_items(object(), Repository(), review_status="pending_review")
    assert (
        result[0]["media"][0]["preview_url"] is None
    )


def test_signed_media_url_uses_service_key_only_server_side(monkeypatch) -> None:
    monkeypatch.setattr(SupabaseObjectStorage, "require_private", lambda self, bucket: None)
    captured = {}

    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {
                "signedURL": "/object/sign/acquisition-staging/media/image.avif?token=short-lived"
            }

    def post(url, **kwargs):
        captured.update(url=url, **kwargs)
        return Response()

    monkeypatch.setattr("api.acquisition.storage.httpx.post", post)
    storage = SupabaseObjectStorage("https://storage.example", "service-secret")
    url = storage.create_signed_url(
        bucket="acquisition-staging", path="media/image.avif", expires_in=300
    )

    assert (
        url
        == "https://storage.example/storage/v1/object/sign/acquisition-staging/media/image.avif?token=short-lived"
    )
    assert captured["json"] == {"expiresIn": 300}
    assert captured["headers"]["Authorization"] == "Bearer service-secret"
    assert "service-secret" not in url


def test_core_media_promotion_is_idempotent_per_listing_position(monkeypatch) -> None:
    listing_id = UUID("00000000-0000-0000-0000-000000000001")
    returned = {
        "id": "media-1",
        "source_url": "https://www.shichengzufang.com/image.jpg",
        "bucket": "acquisition-staging",
        "object_path": "media/hash.jpg",
        "sha256": "b" * 64,
        "byte_size": 10,
        "mime_type": "image/jpeg",
        "position": 0,
    }

    class Result:
        def mappings(self):
            return self

        def one(self):
            return returned

    session = _CapturingSession([Result()])
    repository = ListingRepository(session)
    monkeypatch.setattr(repository, "get_for_update", lambda value: value)
    assert repository.add_media(listing_id, [{**returned, "status": "staged"}]) == [
        returned
    ]
    statement = session.statements[0]
    assert "INSERT INTO listing_media" in statement
    assert "ON CONFLICT (listing_id,position) DO UPDATE" in statement


def test_promotion_passes_raw_evidence_before_media_and_audit(monkeypatch) -> None:
    listing_id = UUID("00000000-0000-0000-0000-000000000004")
    observation_id = UUID("00000000-0000-0000-0000-000000000005")
    calls: list[tuple[str, object]] = []
    candidate = {
        "item_id": "item-1",
        "revision_id": "revision-1",
        "listing_source_id": "00000000-0000-0000-0000-000000000003",
        "external_id": "SG-1001",
        "source_url": "https://www.shichengzufang.com/house/SG-1001.html",
        "observed_at": datetime(2026, 9, 7, tzinfo=UTC),
        "raw_bucket": "acquisition-staging",
        "raw_path": "raw/evidence.html",
        "raw_sha256": "c" * 64,
        "raw_byte_size": 321,
        "raw_content_type": "text/html",
        "review_reason": "material_change",
        "core_listing_id": None,
        "parsed_payload": {"title": "Home", "address": "1 Example Road"},
        "media": [{"position": 0, "status": "staged"}],
    }

    class Repository:
        session = object()

        def review_candidate(self, *_args):
            return candidate

        def mark_media_promoted(self, revision_id):
            calls.append(("staging-media", revision_id))

        def record_promotion(self, **values):
            calls.append(("audit", values))

    def normalize(_session, _request, *, evidence, metadata_extensions):
        calls.append(("normalize", evidence))
        assert metadata_extensions == {"source_details": {}, "source_evidence": {}}
        return SimpleNamespace(
            outcome=OverallOutcome.RECORDED,
            identity=SimpleNamespace(listing_id=listing_id),
            observation_id=observation_id,
        )

    def promote(_session, promoted_listing_id, _media):
        calls.append(("core-media", promoted_listing_id))
        return [{"position": 0}]

    monkeypatch.setattr(service, "normalize_single_listing", normalize)
    monkeypatch.setattr(service, "promote_listing_media", promote)
    result = PromotionService(Repository()).approve("item-1", "reviewer-1")

    assert result["status"] == "approved"
    assert [name for name, _value in calls] == [
        "normalize",
        "core-media",
        "staging-media",
        "audit",
    ]
    assert calls[0][1] == {
        "raw_storage_bucket": "acquisition-staging",
        "raw_storage_path": "raw/evidence.html",
        "raw_content_sha256": "c" * 64,
        "raw_content_type": "text/html",
        "raw_byte_size": 321,
    }

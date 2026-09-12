import inspect
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from api.acquisition.adapters.shichengzufang import ShichengzufangAdapter
from api.acquisition.domain import (
    ClaimedJob,
    DiscoveryPage,
    FetchResponse,
    JobMode,
    JobParameters,
    ListingDetail,
    SourceSnapshot,
)
from api.acquisition.matching import listing_similarity, match_resolution
from api.acquisition.repository import AcquisitionRepository
from api.acquisition.routes import (
    bulk_publish_drafts,
    delete_core_listing,
    update_core_listing,
)
from api.acquisition.schemas import (
    BulkPublishCommand,
    CoreListingDelete,
    CoreListingUpdate,
    SourceScheduleUpdate,
)
from api.acquisition.service import AcquisitionRunner, PromotionService
from api.security.auth import AuthenticatedPrincipal


def test_incremental_job_accepts_a_bounded_publication_window() -> None:
    parameters = JobParameters(
        item_limit=100,
        page_limit=10,
        request_interval_ms=1000,
        mode=JobMode.INCREMENTAL,
        published_from="2026-09-11T00:00:00+08:00",
        published_to="2026-09-12T00:00:00+08:00",
        overlap_hours=24,
    )

    assert parameters.published_from == datetime(2026, 9, 10, 16, tzinfo=UTC)
    assert parameters.published_to == datetime(2026, 9, 11, 16, tzinfo=UTC)


def test_collection_limits_are_optional_but_zero_remains_invalid() -> None:
    parameters = JobParameters(request_interval_ms=1000)

    assert parameters.item_limit is None
    assert parameters.page_limit is None
    with pytest.raises(ValueError):
        JobParameters(item_limit=0, request_interval_ms=1000)


def test_admin_listing_update_is_versioned_and_attributed() -> None:
    calls = []

    class Repository:
        def update_core_listing(self, listing_id, **values):
            calls.append((listing_id, values))
            return {"id": listing_id}

    listing_id = "00000000-0000-0000-0000-000000000001"
    result = update_core_listing(
        listing_id,
        CoreListingUpdate(title="Corrected title", reason="verified source"),
        AuthenticatedPrincipal("admin-1", {}),
        Repository(),
    )
    assert result["id"] == listing_id
    assert calls[0][1] == {
        "actor": "admin-1",
        "reason": "verified source",
        "changes": {"title": "Corrected title"},
    }


def test_admin_listing_delete_requires_exact_identity_confirmation() -> None:
    class Repository:
        def delete_core_listing(self, *_args, **_kwargs):
            raise AssertionError("mismatched confirmation must not reach persistence")

    with pytest.raises(Exception) as error:
        delete_core_listing(
            "00000000-0000-0000-0000-000000000001",
            CoreListingDelete(
                confirmation="00000000-0000-0000-0000-000000000002",
                reason="duplicate record",
            ),
            AuthenticatedPrincipal("admin-1", {}),
            Repository(),
        )
    assert getattr(error.value, "status_code", None) == 422


def test_scheduler_uses_a_rolling_day_when_no_watermark_exists() -> None:
    repository_source = inspect.getsource(
        AcquisitionRepository.enqueue_due_scheduled_jobs
    )

    assert "else now - timedelta(hours=24)" in repository_source


def test_reconciliation_rejects_a_partial_date_window() -> None:
    with pytest.raises(ValueError, match="full inventory"):
        JobParameters(
            item_limit=100,
            page_limit=10,
            request_interval_ms=1000,
            mode=JobMode.INVENTORY_RECONCILIATION,
            published_from="2026-09-11T00:00:00+08:00",
        )


def test_continuous_schedule_has_safe_frequency_bounds() -> None:
    schedule = SourceScheduleUpdate(
        enabled=True,
        incremental_interval_minutes=30,
        reconciliation_interval_hours=24,
    )
    assert schedule.enabled is True
    with pytest.raises(ValueError):
        SourceScheduleUpdate(
            enabled=True,
            incremental_interval_minutes=5,
            reconciliation_interval_hours=24,
        )


def test_bulk_publish_command_is_bounded() -> None:
    assert BulkPublishCommand(listing_ids=["listing-1"]).listing_ids == ["listing-1"]
    with pytest.raises(ValueError):
        BulkPublishCommand(listing_ids=[])
    with pytest.raises(ValueError):
        BulkPublishCommand(listing_ids=[str(index) for index in range(101)])


def test_bulk_publish_reports_each_listing_without_reversing_siblings() -> None:
    class Repository:
        session = SimpleNamespace(begin_nested=lambda: nullcontext())

        @staticmethod
        def publish_listing(listing_id: str, publisher: str):
            if listing_id == "missing":
                return None
            return {
                "id": listing_id,
                "publication_status": "published",
                "published_by": publisher,
            }

    results = bulk_publish_drafts(
        BulkPublishCommand(listing_ids=["listing-1", "missing"]),
        AuthenticatedPrincipal("reviewer", {}),
        Repository(),
    )

    assert results[0]["publication_status"] == "published"
    assert results[1] == {"id": "missing", "status": "conflict"}


def test_adapter_extracts_source_publication_and_update_times() -> None:
    detail = ShichengzufangAdapter().extract(
        """
        <html><head><script type="application/ld+json">
        {"sku":"SG-9","name":"NUS room","address":"Kent Ridge",
         "datePublished":"2026-09-11T09:30:00+08:00",
         "dateModified":"2026-09-11T10:15:00+08:00"}
        </script></head><body></body></html>
        """,
        "https://www.shichengzufang.com/house/SG-9.html",
    )

    assert detail.source_published_at == datetime(2026, 9, 11, 1, 30, tzinfo=UTC)
    assert detail.source_updated_at == datetime(2026, 9, 11, 2, 15, tzinfo=UTC)


def test_adapter_extracts_relative_source_publication_time() -> None:
    before = datetime.now(UTC)
    detail = ShichengzufangAdapter().extract(
        """
        <html><body><h1 class="node-view-title">NUS room</h1>
        <div><label>日期</label> 3小时前</div>
        <div><label>地址</label> Kent Ridge</div></body></html>
        """,
        "https://www.shichengzufang.com/house/SG-10.html",
    )

    assert detail.source_published_at is not None
    age = before - detail.source_published_at
    assert 2.9 * 60 * 60 < age.total_seconds() < 3.1 * 60 * 60


def test_similarity_requires_address_and_media_for_automatic_update() -> None:
    incoming = {
        "address": "10 Kent Ridge Crescent",
        "title": "NUS common room",
        "description": "Walk to campus",
        "asking_rent": 1200,
        "bedrooms": 1,
    }
    candidate = dict(incoming)

    text_only, _ = listing_similarity(incoming, candidate)
    with_media, signals = listing_similarity(
        incoming,
        candidate,
        incoming_image_hashes={"same-image"},
        candidate_image_hashes={"same-image"},
    )

    assert match_resolution(text_only) == "review"
    assert match_resolution(with_media) == "auto_update"
    assert signals["image_match"] is True


def test_approved_disappearance_soft_marks_the_core_listing_unavailable() -> None:
    calls: list[object] = []

    class Repository:
        def review_candidate(self, *_args):
            return {
                "item_id": "item-1",
                "revision_id": "revision-1",
                "review_reason": "suspected_unavailable",
                "core_listing_id": "listing-1",
            }

        def mark_listing_unavailable(self, listing_id):
            calls.append(("unavailable", listing_id))
            return True

        def record_promotion(self, **values):
            calls.append(("audit", values))

    result = PromotionService(Repository()).approve("item-1", "reviewer-1")

    assert result["status"] == "approved"
    assert calls[0] == ("unavailable", "listing-1")
    assert calls[1][1]["promotion_result"]["core_status_changed"] is True


def test_incremental_runner_filters_a_listing_outside_the_publication_window() -> None:
    checkpoints: list[dict[str, object]] = []

    class Adapter:
        parser_version = "parser-v1"

        def validate_snapshot(self, _snapshot):
            pass

        def validate_url(self, url):
            return url

        def discover(self, _html, _url):
            return DiscoveryPage(listing_urls=("https://www.shichengzufang.com/old",))

        def extract(self, _html, detail_url):
            return ListingDetail(
                external_id="old",
                source_url=detail_url,
                title="Old room",
                address="Kent Ridge",
                source_published_at=datetime(2026, 9, 9, tzinfo=UTC),
            )

    class Repository:
        def heartbeat(self, _job, _worker, _lease, checkpoint):
            checkpoints.append(dict(checkpoint))
            return True

        def add_event(self, *_args):
            pass

        def commit(self):
            pass

        def rollback(self):
            pass

        def transition(self, *_args):
            pass

        def accept_revision(self, **_kwargs):
            raise AssertionError("outside-window listing must not enter staging")

    class Storage:
        def put(self, **_kwargs):
            return SimpleNamespace()

    now = datetime(2026, 9, 12, tzinfo=UTC)
    job = ClaimedJob(
        id="job",
        source_id="source",
        snapshot=SourceSnapshot(
            adapter_version="1.0.0",
            parser_version="parser-v1",
            start_url="https://www.shichengzufang.com/",
        ),
        parameters=JobParameters(
            item_limit=10,
            page_limit=1,
            request_interval_ms=250,
            published_from=datetime(2026, 9, 10, tzinfo=UTC),
            published_to=now,
        ),
        checkpoint={},
        lease_owner="worker",
        lease_expires_at=now + timedelta(minutes=1),
    )
    executor = SimpleNamespace(
        fetch=lambda url: FetchResponse(url, 200, b"html", "text/html")
    )

    AcquisitionRunner(
        Repository(),
        Adapter(),
        executor,
        Storage(),
        bucket="staging",
        lease_seconds=60,
        sleep=lambda _seconds: None,
    ).execute(job)

    assert checkpoints[-1]["filtered_out_count"] == 1
    assert checkpoints[-1]["item_count"] == 0
    assert checkpoints[-1]["coverage_complete"] is True

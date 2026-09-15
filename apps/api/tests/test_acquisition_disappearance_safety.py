"""Regression coverage for REPAIR-003 disappearance safety."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

from api.acquisition.domain import (
    ClaimedJob,
    DiscoveryPage,
    FetchResponse,
    JobParameters,
    ListingDetail,
    SourceSnapshot,
    StoredObject,
)
from api.acquisition.repository import AcquisitionRepository
from api.acquisition.service import AcquisitionRunner


class _Rows:
    def __init__(self, *, rowcount: int = 0) -> None:
        self.rowcount = rowcount

    def mappings(self):
        return self

    def __iter__(self):
        return iter(())


class _CapturingSession:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, statement, _parameters=None):
        self.statements.append(str(statement))
        return _Rows()


def test_bounded_or_partial_discovery_cannot_record_a_comparable_omission() -> None:
    session = _CapturingSession()

    AcquisitionRepository(session)._record_comparable_run_omissions("job-1")

    omission_sql = session.statements[0]
    assert "current_job" in omission_sql
    assert "checkpoint->>'coverage_complete'='true'" in omission_sql
    assert "prior.checkpoint->>'coverage_complete'='true'" in omission_sql
    assert "parameters->>'mode'='inventory_reconciliation'" in omission_sql
    assert "overlap" in omission_sql
    assert "consecutive_missing_runs=item.consecutive_missing_runs+1" in omission_sql
    assert not any("UPDATE listings" in statement for statement in session.statements)


class _Adapter:
    parser_version = "parser-v1"

    def validate_snapshot(self, _snapshot):
        return None

    def validate_url(self, url):
        return url

    def discover(self, _html, _url):
        return DiscoveryPage(
            listing_urls=(),
            next_page_url="https://www.shichengzufang.com/rentals?page=2",
        )


class _Executor:
    def fetch(self, url):
        return FetchResponse(url, 200, b"discovery", "text/html")


class _Repository:
    def __init__(self) -> None:
        self.checkpoints = []

    def heartbeat(self, _job_id, _worker_id, _lease_seconds, checkpoint):
        self.checkpoints.append(dict(checkpoint))
        return True

    def transition(self, _job_id, _worker_id, _status):
        return None

    def commit(self):
        return None

    def rollback(self):
        return None


def test_page_bounded_run_records_incomplete_coverage_evidence() -> None:
    now = datetime.now(UTC)
    job = ClaimedJob(
        id="job-1",
        source_id="source-1",
        snapshot=SourceSnapshot(
            adapter_version="1.1.0",
            parser_version="parser-v1",
            start_url="https://www.shichengzufang.com/rentals",
        ),
        parameters=JobParameters(item_limit=10, page_limit=1, request_interval_ms=250),
        checkpoint={},
        lease_owner="worker-1",
        lease_expires_at=now + timedelta(minutes=1),
    )
    repository = _Repository()

    AcquisitionRunner(
        repository,
        _Adapter(),
        _Executor(),
        object(),
        bucket="acquisition-staging",
        lease_seconds=60,
        sleep=lambda _seconds: None,
    ).execute(job)

    assert repository.checkpoints[-1]["coverage_complete"] is False
    assert repository.checkpoints[-1]["coverage_termination"] == "bounded_or_partial"


class _SinglePageAdapter(_Adapter):
    def discover(self, _html, _url):
        return DiscoveryPage(
            listing_urls=(
                "https://www.shichengzufang.com/one.html",
                "https://www.shichengzufang.com/two.html",
            )
        )

    def extract(self, _html, url):
        return ListingDetail(
            external_id=url.rsplit("/", 1)[-1],
            source_url=url,
            title="Listing",
            address="1 Test Road",
        )


class _SinglePageRepository(_Repository):
    def latest_payload(self, _source_id, _external_id):
        return None

    def accept_revision(self, **_values):
        return "item-1", True

    def add_event(self, *_values):
        return None


class _Storage:
    def put(self, *, bucket, path, content, content_type):
        return StoredObject(
            bucket=bucket,
            path=path,
            sha256=hashlib.sha256(content).hexdigest(),
            byte_size=len(content),
            content_type=content_type,
        )


def test_item_bounded_single_page_run_does_not_claim_complete_coverage() -> None:
    now = datetime.now(UTC)
    job = ClaimedJob(
        id="job-1",
        source_id="source-1",
        snapshot=SourceSnapshot(
            adapter_version="1.1.0",
            parser_version="parser-v1",
            start_url="https://www.shichengzufang.com/rentals",
        ),
        parameters=JobParameters(item_limit=1, page_limit=1, request_interval_ms=250),
        checkpoint={},
        lease_owner="worker-1",
        lease_expires_at=now + timedelta(minutes=1),
    )
    repository = _SinglePageRepository()

    AcquisitionRunner(
        repository,
        _SinglePageAdapter(),
        _Executor(),
        _Storage(),
        bucket="acquisition-staging",
        lease_seconds=60,
        sleep=lambda _seconds: None,
    ).execute(job)

    assert repository.checkpoints[-1]["coverage_complete"] is False
    assert repository.checkpoints[-1]["coverage_termination"] == "bounded_or_partial"

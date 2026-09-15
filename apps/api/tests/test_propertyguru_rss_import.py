from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api.acquisition import routes
from api.acquisition.adapters import network_adapter_for
from api.acquisition.domain import AcquisitionError, SourceSnapshot, StoredObject
from api.acquisition.feed_import import (
    PROPERTYGURU_PARSER_VERSION,
    PropertyGuruRssImportService,
    PropertyGuruRssParser,
)
from api.acquisition.routes import import_propertyguru_rss, update_source_schedule
from api.acquisition.schemas import PropertyGuruRssImport, SourceScheduleUpdate
from api.config import settings
from api.main import app
from api.security.auth import AuthenticatedPrincipal, authorize_listing_acquisition

FIXTURE = (
    Path(__file__).parent
    / "fixtures"
    / "acquisition"
    / "propertyguru_rent.xml"
)


def test_propertyguru_rss_parses_only_feed_evidence() -> None:
    entries = PropertyGuruRssParser().parse(FIXTURE.read_bytes())

    assert len(entries) == 2
    first = entries[0].detail
    assert first.external_id == "PG-25001234"
    assert first.address == "123 Example Avenue 4, Singapore 560123"
    assert first.asking_rent == 1250
    assert first.property_type == "hdb_block"
    assert first.source_published_at.isoformat() == "2026-09-15T00:30:00+00:00"
    assert first.images == ()
    assert first.contact.model_dump() == {
        "name": None,
        "phone": None,
        "whatsapp": None,
        "wechat": None,
    }
    assert first.source_details.labeled_fields["detail_page_crawled"] == "false"
    assert entries[1].detail.external_id == "25005678"


@pytest.mark.parametrize(
    "content,message",
    [
        (b"<!DOCTYPE rss><rss><channel><item /></channel></rss>", "DTD"),
        (b"<rss><channel /></rss>", "no items"),
        (
            b"<rss><channel><item><title>x</title><link>https://evil.example/1</link><address>1 Test Road</address></item></channel></rss>",
            "approved PropertyGuru origin",
        ),
        (
            b"<rss><channel><item><title>x</title><link>https://www.propertyguru.com.sg/listing/1</link></item></channel></rss>",
            "does not provide an address",
        ),
    ],
)
def test_propertyguru_rss_fails_closed(content: bytes, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        PropertyGuruRssParser().parse(content)


def test_propertyguru_rss_cannot_enter_network_worker() -> None:
    snapshot = SourceSnapshot(
        adapter_key="propertyguru_rss",
        adapter_version="1.0.0",
        parser_version=PROPERTYGURU_PARSER_VERSION,
        allowed_domain="www.propertyguru.com.sg",
        start_url="https://www.propertyguru.com.sg/rss/rent",
    )
    with pytest.raises(AcquisitionError) as error:
        network_adapter_for(snapshot)
    assert error.value.code == "ADAPTER.IMPORT_ONLY"


def test_propertyguru_rss_import_is_disabled_outside_local_environments(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    command = PropertyGuruRssImport(
        filename="rent.xml",
        content=FIXTURE.read_text(),
        acknowledge_noncommercial=True,
    )
    with pytest.raises(HTTPException) as error:
        import_propertyguru_rss(
            command,
            AuthenticatedPrincipal("admin", {}),
            object(),
        )
    assert error.value.status_code == 403
    assert error.value.detail["code"] == "ACQUISITION.LOCAL_IMPORT_DISABLED"


def test_propertyguru_rss_schedule_is_rejected() -> None:
    class Repository:
        def source_adapter_key(self, _source_id: str) -> str:
            return "propertyguru_rss"

    with pytest.raises(HTTPException) as error:
        update_source_schedule(
            __import__("uuid").UUID("00000000-0000-0000-0000-000000000001"),
            SourceScheduleUpdate(
                enabled=True,
                incremental_interval_minutes=60,
                reconciliation_interval_hours=24,
            ),
            AuthenticatedPrincipal("admin", {}),
            Repository(),
        )
    assert error.value.status_code == 409
    assert error.value.detail["code"] == "ACQUISITION.IMPORT_ONLY_SOURCE"


class _Storage:
    def __init__(self) -> None:
        self.objects: list[StoredObject] = []

    def put(
        self, *, bucket: str, path: str, content: bytes, content_type: str
    ) -> StoredObject:
        stored = StoredObject(
            bucket,
            path,
            hashlib.sha256(content).hexdigest(),
            len(content),
            content_type,
        )
        self.objects.append(stored)
        return stored


class _Repository:
    def __init__(self) -> None:
        self.accepted: list[dict] = []
        self.events: list[tuple[str, str, dict]] = []
        self.checkpoint: dict | None = None

    def create_propertyguru_rss_import(self, **_values):
        return "source-1", "job-1"

    def known_stored_object(self, *_values):
        return None

    def latest_payload(self, *_values):
        return None

    def accept_revision(self, **values):
        self.accepted.append(values)
        return f"item-{len(self.accepted)}", True

    def add_event(self, job_id: str, event_type: str, payload: dict):
        self.events.append((job_id, event_type, payload))

    def complete_propertyguru_rss_import(self, _job_id: str, checkpoint: dict):
        self.checkpoint = checkpoint

    def get_job(self, _job_id: str):
        return {"id": "job-1", "status": "completed", "checkpoint": self.checkpoint}


def test_import_service_preserves_raw_items_and_stages_review_revisions() -> None:
    repository = _Repository()
    storage = _Storage()

    result = PropertyGuruRssImportService(
        repository, storage, bucket="review-test"
    ).import_feed(
        FIXTURE.read_bytes(), filename="propertyguru-rent.xml", requested_by="admin"
    )

    assert result["status"] == "completed"
    assert len(repository.accepted) == 2
    assert all(item["media"] == [] for item in repository.accepted)
    assert all(item["contact_payload"] is None for item in repository.accepted)
    assert all(item["parser_version"] == PROPERTYGURU_PARSER_VERSION for item in repository.accepted)
    assert all(obj.path.startswith("raw/propertyguru-rss/") for obj in storage.objects)
    assert repository.checkpoint == {
        "item_count": 2,
        "created_revision_count": 2,
        "unchanged_count": 0,
        "coverage_complete": False,
        "coverage_termination": "rss_snapshot_not_full_inventory",
        "network_detail_fetches": 0,
        "media_kept_count": 0,
    }


def test_propertyguru_rss_http_import_contract(monkeypatch) -> None:
    repository = _Repository()
    storage = _Storage()
    monkeypatch.setattr(settings, "APP_ENV", "local")
    monkeypatch.setattr(routes, "SupabaseObjectStorage", lambda *_args: storage)
    app.dependency_overrides[routes._repository] = lambda: repository
    app.dependency_overrides[authorize_listing_acquisition] = lambda: (
        AuthenticatedPrincipal("admin", {})
    )
    try:
        response = TestClient(app).post(
            "/api/v1/acquisition/imports/propertyguru-rss",
            json={
                "filename": "propertyguru-rent.xml",
                "content": FIXTURE.read_text(),
                "acknowledge_noncommercial": True,
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["status"] == "completed"
    assert len(repository.accepted) == 2

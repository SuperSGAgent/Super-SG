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
    NINETYNINE_PARSER_VERSION,
    Authorized99coImportService,
    Authorized99coParser,
)
from api.acquisition.routes import import_99co_authorized, update_source_schedule
from api.acquisition.schemas import Authorized99coImport, SourceScheduleUpdate
from api.config import settings
from api.main import app
from api.security.auth import AuthenticatedPrincipal, authorize_listing_acquisition

FIXTURE = Path(__file__).parent / "fixtures" / "acquisition" / "99co_authorized.csv"


def test_authorized_csv_parses_structured_facts_and_removes_contact_lines() -> None:
    entry = (
        Authorized99coParser()
        .parse(FIXTURE.read_bytes(), filename=FIXTURE.name)[0]
        .detail
    )
    assert entry.external_id == "AUTH-001"
    assert entry.asking_rent == 1450
    assert entry.property_type == "hdb_block"
    assert entry.available_from.isoformat() == "2026-10-01"
    assert entry.description == "Bright room near transit."
    assert entry.images == ()
    assert entry.contact.model_dump() == {
        "name": None,
        "phone": None,
        "whatsapp": None,
        "wechat": None,
    }
    assert entry.source_details.feature_codes == ("air_conditioning", "wifi")
    assert entry.source_details.tenant_requirement_codes == (
        "no_smoking",
        "single_occupant",
    )
    assert entry.source_details.labeled_fields["network_access"] == "false"


def test_authorized_json_uses_same_contract() -> None:
    content = b'[{"listing_url":"https://99.co/singapore/rent/property/test-99999","title":"Test","address":"1 Test Road","asking_rent":"2000"}]'
    entry = Authorized99coParser().parse(content, filename="authorized.json")[0].detail
    assert entry.external_id == "99999"
    assert entry.asking_rent == 2000


@pytest.mark.parametrize(
    ("content", "filename", "message"),
    [
        (
            b"listing_url,title,address,phone\nhttps://www.99.co/x,Test,1 Road,81234567\n",
            "x.csv",
            "prohibited",
        ),
        (
            b"listing_url,title,address\nhttps://evil.example/x,Test,1 Road\n",
            "x.csv",
            "approved 99.co",
        ),
        (
            b"listing_url,title,address,unknown\nhttps://www.99.co/x,Test,1 Road,x\n",
            "x.csv",
            "unsupported",
        ),
        (b"[]", "x.json", "no listings"),
        (b"[]", "x.xml", "csv or .json"),
    ],
)
def test_authorized_import_fails_closed(
    content: bytes, filename: str, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        Authorized99coParser().parse(content, filename=filename)


def test_authorized_source_cannot_enter_network_worker() -> None:
    snapshot = SourceSnapshot(
        adapter_key="99co_authorized",
        adapter_version="1.0.0",
        parser_version=NINETYNINE_PARSER_VERSION,
        allowed_domain="www.99.co",
        start_url="https://www.99.co/",
    )
    with pytest.raises(AcquisitionError) as error:
        network_adapter_for(snapshot)
    assert error.value.code == "ADAPTER.IMPORT_ONLY"


def test_authorized_import_is_disabled_outside_local_environments(monkeypatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    command = Authorized99coImport(
        filename="authorized.csv",
        content=FIXTURE.read_text(),
        authorization_reference="agreement-123",
        acknowledge_authorized=True,
    )
    with pytest.raises(HTTPException) as error:
        import_99co_authorized(command, AuthenticatedPrincipal("admin", {}), object())
    assert error.value.status_code == 403
    assert error.value.detail["code"] == "ACQUISITION.LOCAL_IMPORT_DISABLED"


def test_authorized_source_schedule_is_rejected() -> None:
    class Repository:
        def source_adapter_key(self, _source_id: str) -> str:
            return "99co_authorized"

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


class _Storage:
    def __init__(self) -> None:
        self.objects: list[StoredObject] = []
        self.contents: list[bytes] = []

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
        self.contents.append(content)
        return stored


class _Repository:
    def __init__(self) -> None:
        self.accepted: list[dict] = []
        self.events: list[tuple[str, str, dict]] = []
        self.checkpoint: dict | None = None

    def create_99co_authorized_import(self, **_values):
        return "source-1", "job-1"

    def known_stored_object(self, *_values):
        return None

    def latest_payload(self, *_values):
        return None

    def accept_revision(self, **values):
        self.accepted.append(values)
        return "item-1", True

    def add_event(self, job_id: str, event_type: str, payload: dict):
        self.events.append((job_id, event_type, payload))

    def complete_99co_authorized_import(self, _job_id: str, checkpoint: dict):
        self.checkpoint = checkpoint

    def get_job(self, _job_id: str):
        return {"id": "job-1", "status": "completed", "checkpoint": self.checkpoint}


def test_service_stages_review_without_network_media_or_contacts() -> None:
    repository, storage = _Repository(), _Storage()
    result = Authorized99coImportService(
        repository, storage, bucket="review-test"
    ).import_file(
        FIXTURE.read_bytes(),
        filename=FIXTURE.name,
        requested_by="admin",
        authorization_reference="agreement-123",
    )
    assert result["status"] == "completed"
    assert len(repository.accepted) == 1
    assert repository.accepted[0]["media"] == []
    assert repository.accepted[0]["contact_payload"] is None
    assert storage.objects[0].path.startswith("raw/99co-authorized/")
    assert b"8123" not in storage.contents[0]
    assert b"Contact agent" not in storage.contents[0]
    assert repository.checkpoint["network_detail_fetches"] == 0
    assert repository.checkpoint["contacts_kept_count"] == 0


def test_authorized_http_import_contract(monkeypatch) -> None:
    repository, storage = _Repository(), _Storage()
    monkeypatch.setattr(settings, "APP_ENV", "local")
    monkeypatch.setattr(routes, "SupabaseObjectStorage", lambda *_args: storage)
    app.dependency_overrides[routes._repository] = lambda: repository
    app.dependency_overrides[authorize_listing_acquisition] = lambda: (
        AuthenticatedPrincipal("admin", {})
    )
    try:
        response = TestClient(app).post(
            "/api/v1/acquisition/imports/99co-authorized",
            json={
                "filename": FIXTURE.name,
                "content": FIXTURE.read_text(),
                "authorization_reference": "agreement-123",
                "acknowledge_authorized": True,
            },
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 201
    assert response.json()["status"] == "completed"
    assert len(repository.accepted) == 1

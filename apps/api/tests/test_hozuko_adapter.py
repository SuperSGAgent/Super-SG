from datetime import UTC, date, datetime

import pytest
from fastapi import HTTPException

from api.acquisition.adapters.hozuko import HozukoAdapter
from api.acquisition.domain import AcquisitionError, JobParameters, SourceSnapshot
from api.acquisition.routes import create_job
from api.acquisition.schemas import JobCreate
from api.config import settings
from api.security.auth import AuthenticatedPrincipal


def _snapshot() -> SourceSnapshot:
    return SourceSnapshot(
        adapter_key="hozuko",
        adapter_version="1.0.0",
        parser_version="hozuko-html-v2",
        allowed_domain="www.hozuko.com",
        start_url="https://www.hozuko.com/rental/sitemap/0.xml",
        executor_mode="http",
    )


def test_scope_is_local_sitemap_listing_and_public_media_only(monkeypatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "local")
    adapter = HozukoAdapter()
    adapter.validate_snapshot(_snapshot())
    adapter.validate_url(
        "https://www.hozuko.com/rental/hdb-common-room-518-road-VMVCQVxm4"
    )
    adapter.validate_url(
        "https://imagedelivery.net/qzi2x6v8_o62YNcM2XaYYg/2b3a0665-1bdb-4f1b-bc31-caf3f23d0f00/public"
    )
    for forbidden in (
        "https://www.hozuko.com/api/listings",
        "https://www.hozuko.com/for-rent/search",
        "https://www.hozuko.com/login",
        "https://www.hozuko.com/agent/someone",
        "https://example.com/rental/home-VMVCQVxm4",
        "https://imagedelivery.net/other-account/id/public",
    ):
        with pytest.raises(AcquisitionError) as error:
            adapter.validate_url(forbidden)
        assert error.value.code == "ADAPTER.URL_NOT_ALLOWED"


def test_adapter_is_disabled_outside_local_environments(monkeypatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    with pytest.raises(AcquisitionError) as error:
        HozukoAdapter().validate_snapshot(_snapshot())
    assert error.value.code == "ADAPTER.LOCAL_ONLY"


def test_sitemap_discovery_orders_latest_and_ignores_other_paths(monkeypatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "local")
    result = HozukoAdapter().discover(
        """<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
        <url><loc>https://www.hozuko.com/rental/hdb-room-one-AAAA00001</loc><lastmod>2026-09-14T10:00:00Z</lastmod></url>
        <url><loc>https://www.hozuko.com/rental/condo-room-two-BBBB00002</loc><lastmod>2026-09-15T10:00:00Z</lastmod></url>
        <url><loc>https://www.hozuko.com/for-rent/search</loc><lastmod>2026-09-16T10:00:00Z</lastmod></url>
        </urlset>""",
        "https://www.hozuko.com/rental/sitemap/0.xml",
    )
    assert result.listing_urls == (
        "https://www.hozuko.com/rental/condo-room-two-BBBB00002",
        "https://www.hozuko.com/rental/hdb-room-one-AAAA00001",
    )


def test_detail_uses_json_ld_full_text_and_never_collects_contacts(monkeypatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "local")
    detail = HozukoAdapter().extract(
        """
        <script type="application/ld+json">[
          {"@type":"RealEstateListing","name":"HDB Common Room for Rent at 518 Woodlands Drive 14, Woodlands",
           "description":"Verified SGD800/mo room. Available immediately.",
           "image":["https://imagedelivery.net/qzi2x6v8_o62YNcM2XaYYg/2b3a0665-1bdb-4f1b-bc31-caf3f23d0f00/public","https://example.com/bad.jpg"],
           "offers":{"priceCurrency":"SGD","price":800},
           "about":{"@type":"Room","address":{"streetAddress":"518 Woodlands Drive 14","addressLocality":"Woodlands","postalCode":"730518"},"geo":{"latitude":1.43,"longitude":103.79}}}
        ]</script>
        <main><h1>HDB Common Room for Rent</h1><p>Utilities included</p><p>Available from 01 Oct 2026</p>
        <p>Preferred lease:</p><p>Minimum lease information</p><p>1 year</p>
        <h2>Description</h2><p>Furnished room with WiFi and aircon. Single pax only. Contact me for more info.</p><p>WhatsApp 8123 4567 for viewing</p>
        <h2>Location and Nearby Places</h2></main>
        """,
        "https://www.hozuko.com/rental/hdb-common-room-518-road-VMVCQVxm4",
    )
    assert detail.external_id == "VMVCQVxm4"
    assert detail.asking_rent == 800
    assert detail.room_type == "Common Room"
    assert detail.property_type == "hdb_block"
    assert detail.available_from == date(2026, 10, 1)
    assert detail.address == "518 Woodlands Drive 14, Singapore 730518"
    assert detail.source_details.feature_codes == (
        "utilities_included",
        "air_conditioning",
        "internet_included",
        "furnished",
    )
    assert detail.source_details.tenant_requirement_codes == ("single_only",)
    assert detail.source_details.labeled_fields["preferred_lease"] == "1 year"
    assert (
        detail.source_details.labeled_fields["description_contact_redacted"] == "true"
    )
    assert "8123" not in (detail.description or "")
    assert "contact me" not in (detail.description or "").lower()
    assert len(detail.images) == 1
    assert detail.contact.phone is None


def test_job_enforces_local_environment_and_rate_floor(monkeypatch) -> None:
    class Repository:
        def create_job(self, **_values):
            return {"id": "job"}

    command = JobCreate(
        source_id="source",
        snapshot=_snapshot(),
        parameters=JobParameters(
            item_limit=1,
            page_limit=1,
            request_interval_ms=1_999,
            strict_publication_window=False,
            published_from=datetime(2026, 9, 14, tzinfo=UTC),
            published_to=datetime(2026, 9, 15, tzinfo=UTC),
        ),
    )
    monkeypatch.setattr(settings, "APP_ENV", "local")
    with pytest.raises(HTTPException) as error:
        create_job(command, AuthenticatedPrincipal("admin", {}), Repository())
    assert error.value.status_code == 422
    monkeypatch.setattr(settings, "APP_ENV", "production")
    command = command.model_copy(
        update={
            "parameters": command.parameters.model_copy(
                update={"request_interval_ms": 2_000}
            )
        }
    )
    with pytest.raises(HTTPException) as error:
        create_job(command, AuthenticatedPrincipal("admin", {}), Repository())
    assert error.value.status_code == 403


def test_job_rejects_unbounded_strict_or_reconciliation_runs(monkeypatch) -> None:
    class Repository:
        def create_job(self, **_values):
            return {"id": "job"}

    monkeypatch.setattr(settings, "APP_ENV", "local")
    base = JobParameters(
        item_limit=1,
        page_limit=1,
        request_interval_ms=2_000,
        strict_publication_window=False,
    )
    for parameters in (
        base.model_copy(update={"item_limit": None}),
        base.model_copy(update={"page_limit": None}),
        base.model_copy(update={"strict_publication_window": True}),
        base.model_copy(update={"mode": "inventory_reconciliation"}),
    ):
        with pytest.raises(HTTPException) as error:
            create_job(
                JobCreate(
                    source_id="source", snapshot=_snapshot(), parameters=parameters
                ),
                AuthenticatedPrincipal("admin", {}),
                Repository(),
            )
        assert (
            error.value.detail["code"] == "ACQUISITION.SITEMAP_SOURCE_MUST_BE_BOUNDED"
        )


def test_new_job_accepts_old_version_for_repository_resolution(monkeypatch) -> None:
    recorded = []

    class Repository:
        def create_job(self, **values):
            recorded.append(values)
            return {"id": "new-job"}

    monkeypatch.setattr(settings, "APP_ENV", "local")
    snapshot = _snapshot().model_copy(update={"parser_version": "hozuko-html-v1"})
    result = create_job(
        JobCreate(
            source_id="source",
            snapshot=snapshot,
            parameters=JobParameters(
                item_limit=1,
                page_limit=1,
                request_interval_ms=2_000,
                strict_publication_window=False,
            ),
        ),
        AuthenticatedPrincipal("admin", {}),
        Repository(),
    )
    assert result == {"id": "new-job"}
    # Pass the requested version to persistence so the version upgrade is audited.
    assert recorded[0]["snapshot"] == snapshot
    assert snapshot.parser_version == "hozuko-html-v1"

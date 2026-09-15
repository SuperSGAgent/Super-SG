from datetime import UTC, date, datetime

import pytest
from fastapi import HTTPException

from api.acquisition.adapters.rentinsingapore import RentInSingaporeAdapter
from api.acquisition.domain import AcquisitionError, JobParameters, SourceSnapshot
from api.acquisition.routes import create_job
from api.acquisition.schemas import JobCreate, SourceCreate
from api.config import settings
from api.security.auth import AuthenticatedPrincipal


def _snapshot() -> SourceSnapshot:
    return SourceSnapshot(
        adapter_key="rentinsingapore",
        adapter_version="1.0.0",
        parser_version="rentinsingapore-html-v2",
        allowed_domain="rentinsingapore.com.sg",
        start_url="https://rentinsingapore.com.sg/properties-for-rent",
        executor_mode="http",
    )


def test_source_pair_and_public_url_scope_are_fail_closed(monkeypatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "local")
    adapter = RentInSingaporeAdapter()
    adapter.validate_snapshot(_snapshot())
    with pytest.raises(ValueError):
        SourceCreate(
            name="bad",
            adapter_key="rentinsingapore",
            allowed_domain="www.shichengzufang.com",
        )
    for forbidden in (
        "https://rentinsingapore.com.sg/api/rooms",
        "https://rentinsingapore.com.sg/login",
        "https://rentinsingapore.com.sg/rooms/ID819685/show_number",
        "https://users.rentinsingapore.com.sg/ID819685",
    ):
        with pytest.raises(AcquisitionError) as error:
            adapter.validate_url(forbidden)
        assert error.value.code == "ADAPTER.URL_NOT_ALLOWED"


def test_adapter_is_disabled_outside_local_environments(monkeypatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    with pytest.raises(AcquisitionError) as error:
        RentInSingaporeAdapter().validate_snapshot(_snapshot())
    assert error.value.code == "ADAPTER.LOCAL_ONLY"


def test_discovery_only_accepts_listing_ids_and_forward_pagination(monkeypatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "local")
    page = RentInSingaporeAdapter().discover(
        """
        <a class="room-link" href="/ID819685">Listing</a>
        <a class="room-link" href="/ID819685">Duplicate</a>
        <a href="/rooms/ID819685/show_number">Contact</a>
        <a rel="next" class="next" href="/properties-for-rent/page-2">Next</a>
        <a href="https://example.com/ID1">External</a>
        """,
        "https://rentinsingapore.com.sg/properties-for-rent",
    )
    assert page.listing_urls == ("https://rentinsingapore.com.sg/ID819685",)
    assert (
        page.next_page_url
        == "https://rentinsingapore.com.sg/properties-for-rent/page-2"
    )


def test_detail_preserves_listing_facts_but_redacts_contacts(monkeypatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "local")
    detail = RentInSingaporeAdapter().extract(
        """
        <h1>Three bedroom home</h1>
        <div class="room-street">414 Ang Mo Kio Ave 10 <span>Ang Mo Kio</span></div>
        <div class="room-price">3600 SGD<span>per month</span></div>
        <div class="gallery"><img data-srcset="https://rentinsingapore.com.sg/uploads/picture/file/1/home_large.jpg"></div>
        <p class="room-description" description-text="'WhatsApp 9049 0788 Michelle\nBright 900 sqft home near MRT. Available 15 November 2026. 2 bathrooms.\nCall 8123-4567'"></p>
        <div class="room-details"><ul>
          <li>Published on 15.09.2026</li><li>3 Bedrooms</li><li>HDB</li>
          <li>Long term stay</li><li>Any gender</li><li>Advertised by agent</li>
          <li>Furnished</li><li>Air conditioning</li>
        </ul></div><div class="room-location"></div>
        <input class="js-gmap-lat" value="1.3640848"><input class="js-gmap-lng" value="103.8536456">
        """,
        "https://rentinsingapore.com.sg/ID819685",
    )
    assert detail.external_id == "819685"
    assert detail.asking_rent == 3600
    assert detail.bedrooms == 3
    assert detail.property_type == "hdb_block"
    assert detail.furnishing == "Furnished"
    assert detail.source_published_at == datetime(2026, 9, 14, 16, tzinfo=UTC)
    assert detail.description == (
        "Bright 900 sqft home near MRT. Available 15 November 2026. 2 bathrooms."
    )
    assert detail.available_from == date(2026, 11, 15)
    assert detail.bathrooms == 2
    assert detail.area_sqft == 900
    assert detail.contact.model_dump() == {
        "name": None,
        "phone": None,
        "whatsapp": None,
        "wechat": None,
    }
    assert detail.source_details.feature_codes == (
        "furnished",
        "air_conditioning",
        "long_term",
    )
    assert detail.source_details.tenant_requirement_codes == ("any_gender",)
    assert (
        detail.source_details.labeled_fields["description_contact_redacted"] == "true"
    )
    assert len(detail.images) == 1


def test_room_details_capture_matching_facts_without_promotional_links(monkeypatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "local")
    detail = RentInSingaporeAdapter().extract(
        """
        <h1>Common room near MRT</h1>
        <div class="room-street">692 Choa Chu Kang Crescent</div>
        <div class="room-price">850 SGD<span>per month</span></div>
        <p class="room-description" description-text="'-Singapore 680692\n-Near Yew Tee MRT\n-Rent is $850 for single and $1050 for 2 pax\n-Available from NOW\n-Rent inclusive of utilities bills\n-WA +65 88425440\n-Visit https://example.com'"></p>
        <div class="room-details"><ul>
          <li>Published on 15.09.2026</li><li>Single room</li><li>HDB</li>
          <li>Long term stay</li><li>Any gender</li><li>Furnished</li>
          <li>Internet access</li><li>Air conditioning</li><li>Cooking allowed</li>
        </ul></div><div class="room-location"></div>
        """,
        "https://rentinsingapore.com.sg/ID819711",
    )
    assert detail.source_details.category == "room"
    assert detail.room_type == "Single room"
    assert detail.max_occupants == 2
    assert detail.availability_text == "available now"
    assert detail.source_details.mrt == "Yew Tee"
    assert detail.source_details.labeled_fields["postal_code"] == "680692"
    assert detail.source_details.feature_codes == (
        "furnished",
        "air_conditioning",
        "internet_included",
        "cooking_allowed",
        "long_term",
        "utilities_included",
    )
    assert "88425440" not in (detail.description or "")
    assert "example.com" not in (detail.description or "")


def test_job_endpoint_enforces_local_environment_and_two_second_floor(
    monkeypatch,
) -> None:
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
            published_from=datetime(2026, 9, 14, tzinfo=UTC),
            published_to=datetime(2026, 9, 15, tzinfo=UTC),
        ),
    )
    monkeypatch.setattr(settings, "APP_ENV", "local")
    with pytest.raises(HTTPException) as error:
        create_job(command, AuthenticatedPrincipal("admin", {}), Repository())
    assert error.value.status_code == 422
    assert error.value.detail["code"] == "ACQUISITION.RATE_LIMIT_TOO_LOW"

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
    assert error.value.detail["code"] == "ACQUISITION.LOCAL_SOURCE_DISABLED"

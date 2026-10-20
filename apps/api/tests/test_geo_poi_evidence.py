from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import pytest
from pydantic import ValidationError

from api.enrichment.domain import AddressResolution
from api.enrichment.official_places import parse_hawker_snapshot
from api.enrichment.providers import OneMapAddressProvider
from api.enrichment.registry import HAWKER_DATASET
from api.services.enrichment import _canonical_key

ROW = {
    "ADDRESS": "2 CLEMENTI LOOP LOGIS HUB SINGAPORE 129809",
    "POSTAL": "129809",
    "BLK_NO": "2",
    "ROAD_NAME": "CLEMENTI LOOP",
    "BUILDING": "LOGIS HUB",
    "LATITUDE": "1.32655",
    "LONGITUDE": "103.76336",
}


def resolve(query, *, rows=None, **metadata):
    rows = [ROW] if rows is None else rows
    response = Mock(status_code=200)
    response.json.return_value = {
        "results": rows,
        "found": len(rows),
        "pageNum": 1,
        "totalNumPages": 1,
        **metadata,
    }
    with patch("api.enrichment.providers.httpx.get", return_value=response) as call:
        result = OneMapAddressProvider(token="test-only-token").resolve(query)
        assert call.call_args.kwargs["headers"]["Authorization"] == "test-only-token"
    return result


@pytest.mark.parametrize(
    "query",
    [
        "999999",
        "Clementi",
        "2 Clementi",
        "Clementi Loop",
        "2 WRONG ROAD SINGAPORE 129809",
    ],
)
def test_hints_and_wrong_postal_never_publish_precise_coordinates(query):
    assert resolve(query).latitude is None


@pytest.mark.parametrize(
    "metadata",
    [
        {"found": 2},
        {"totalNumPages": 2},
        {"pageNum": 2},
        {"found": None},
        {"found": True},
    ],
)
def test_incomplete_or_inconsistent_uniqueness_is_not_proof(metadata):
    assert resolve("129809", **metadata).latitude is None


def test_malformed_neighbour_does_not_create_uniqueness():
    assert resolve("129809", rows=[ROW, {"ADDRESS": "bad"}]).latitude is None


@pytest.mark.parametrize(
    "query,precision",
    [("129809", "postal"), ("2 CLEMENTI LOOP", "building"), ("LOGIS HUB", "building")],
)
def test_complete_exact_identity_is_qualified(query, precision):
    result = resolve(query)
    assert result.precision == precision and result.latitude is not None
    assert result.provider_version == "common-elastic-v2"


def test_coarse_resolution_cannot_smuggle_coordinates():
    with pytest.raises(ValidationError):
        AddressResolution(
            query_text="Clementi",
            precision="area",
            ambiguous=False,
            latitude=1.3,
            longitude=103.8,
        )


def metadata():
    now = datetime.now(UTC)
    return {
        "datasetId": HAWKER_DATASET.dataset_id,
        "format": "GEOJSON",
        "lastUpdatedAt": now.isoformat(),
        "coverageStart": (now - timedelta(days=30)).isoformat(),
    }


def raw(*, status="Existing", duplicate=False):
    import json

    feature = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [103.8, 1.3]},
        "properties": {
            "OBJECTID": 1,
            "NAME": "熟食中心",
            "STATUS": status,
            "FMEL_UPD_D": "20260313100124",
            "PHOTOURL": "excluded",
            "contact": "excluded",
        },
    }
    return json.dumps(
        {
            "type": "FeatureCollection",
            "features": [feature, feature] if duplicate else [feature],
        }
    ).encode()


def test_official_parser_keeps_construction_as_unusable_and_discards_contact_photo():
    result = parse_hawker_snapshot(raw(status="Under Construction"), metadata())
    assert result.status == "complete" and len(result.records) == 1
    assert not result.records[0].usable
    assert "PHOTOURL" not in result.records[0].raw_attributes
    assert "contact" not in result.records[0].raw_attributes
    assert result.source_checksum and result.source_release_at


def test_official_reimport_same_release_is_stable():
    dates = metadata()
    assert parse_hawker_snapshot(raw(), dates) == parse_hawker_snapshot(raw(), dates)


@pytest.mark.parametrize(
    "kind", ["duplicate", "unknown_status", "expired", "bad_geometry"]
)
def test_official_invalid_source_cannot_be_complete(kind):
    dates = metadata()
    content = raw(
        duplicate=kind == "duplicate",
        status="unknown" if kind == "unknown_status" else "Existing",
    )
    if kind == "expired":
        dates["coverageStart"] = (datetime.now(UTC) - timedelta(days=731)).isoformat()
    if kind == "bad_geometry":
        content = content.replace(b'"Point"', b'"Polygon"')
    with pytest.raises(ValueError):
        parse_hawker_snapshot(content, dates)


def test_unicode_names_do_not_collapse_to_empty_canonical_key():
    assert _canonical_key("hawker", "甲中心", 1.3, 103.8) != _canonical_key(
        "hawker", "乙中心", 1.3, 103.8
    )


def test_official_adapter_rejects_download_host_before_network_and_redacts_signed_url():
    import httpx

    from api.enrichment.official_places import OfficialPlaceError, OfficialPlaceProvider

    actual_client = httpx.Client
    requests = []

    def handler(request):
        requests.append(request.url.host)
        if request.url.path.endswith("metadata"):
            return httpx.Response(200, json={"code": 0, "data": metadata()})
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {"url": "https://attacker.invalid/private?token=sensitive"},
            },
        )

    transport = httpx.MockTransport(handler)
    with (
        patch(
            "api.enrichment.official_places.httpx.Client",
            side_effect=lambda **kw: actual_client(transport=transport, **kw),
        ),
        pytest.raises(OfficialPlaceError) as caught,
    ):
        OfficialPlaceProvider().fetch(HAWKER_DATASET)
    assert requests == ["api-open.data.gov.sg", "api-open.data.gov.sg"]
    assert "sensitive" not in str(caught.value) and caught.value.__suppress_context__


def test_official_adapter_fences_metadata_change_during_complete_download():
    import httpx

    from api.enrichment.official_places import OfficialPlaceError, OfficialPlaceProvider

    actual_client = httpx.Client
    dates = metadata()
    count = 0

    def handler(request):
        nonlocal count
        if request.url.path.endswith("metadata"):
            count += 1
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": dates
                    if count == 1
                    else {**dates, "coverageStart": datetime.now(UTC).isoformat()},
                },
            )
        if request.url.path.endswith("poll-download"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "url": f"https://s3.ap-southeast-1.amazonaws.com/blobs.data.gov.sg/{HAWKER_DATASET.dataset_id}.geojson"
                    },
                },
            )
        return httpx.Response(200, content=raw())

    with (
        patch(
            "api.enrichment.official_places.httpx.Client",
            side_effect=lambda **kw: actual_client(
                transport=httpx.MockTransport(handler), **kw
            ),
        ),
        pytest.raises(OfficialPlaceError),
    ):
        OfficialPlaceProvider().fetch(HAWKER_DATASET)

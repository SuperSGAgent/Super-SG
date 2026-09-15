from fastapi.testclient import TestClient

from api.acquisition.domain import SourceSnapshot
from api.main import app


def test_99co_import_route_is_removed() -> None:
    response = TestClient(app).post(
        "/api/v1/acquisition/imports/99co-authorized",
        json={
            "filename": "snapshot.csv",
            "content": "listing_url,title,address",
            "authorization_reference": "test",
            "acknowledge_authorized": True,
        },
    )
    assert response.status_code == 404


def test_99co_is_not_a_registered_source_snapshot() -> None:
    try:
        SourceSnapshot(
            adapter_key="99co_authorized",
            adapter_version="1.0.0",
            parser_version="99co-authorized-v1",
            allowed_domain="www.99.co",
            start_url="https://www.99.co/",
        )
    except ValueError as error:
        assert "adapter key is not registered" in str(error)
    else:
        raise AssertionError("retired 99.co source was accepted")

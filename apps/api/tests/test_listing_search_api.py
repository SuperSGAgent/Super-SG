from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient

from api.config import settings
from api.domain.search import ListingSearchResult
from api.main import app
from api.routes import listing_search
from api.services.search import (
    SearchCursorError,
    SearchCursorStaleError,
    _decode_cursor,
    _encode_cursor,
    _location_terms,
    resolve_search_locations,
)

ISSUER = "https://issuer.example.test"
AUDIENCE = "super-sg-api"
KEY = "test-only-verification-key-with-sufficient-length"


def test_lavender_and_penhas_combined_location_resolves_to_searchable_terms() -> None:
    assert _location_terms(("Lavender / 18 Penhas Road",)) == (
        "Lavender",
        "Penhas",
    )


def test_toa_payoh_natural_language_resolves_to_bilingual_address_terms() -> None:
    assert _location_terms(("大巴窑区域",)) == ("Toa Payoh", "大巴窑")


def test_ambiguous_region_is_not_silently_resolved() -> None:
    resolution = resolve_search_locations(("central",))
    assert resolution.status == "ambiguous"
    assert resolution.search_terms == ()


def test_cursor_is_bound_to_request_and_catalog_revision() -> None:
    cursor = _encode_cursor(offset=25, catalog_revision="catalog-a", fingerprint="request-a")
    assert _decode_cursor(cursor, catalog_revision="catalog-a", fingerprint="request-a") == 25
    with pytest.raises(SearchCursorError, match="does not belong"):
        _decode_cursor(cursor, catalog_revision="catalog-a", fingerprint="request-b")
    with pytest.raises(SearchCursorStaleError, match="facts changed"):
        _decode_cursor(cursor, catalog_revision="catalog-b", fingerprint="request-a")


@pytest.fixture(autouse=True)
def configured_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "JWT_TRUSTED_ISSUER", ISSUER)
    monkeypatch.setattr(settings, "JWT_TRUSTED_AUDIENCE", AUDIENCE)
    monkeypatch.setattr(settings, "JWT_SIGNATURE_ALGORITHM", "HS256")
    monkeypatch.setattr(settings, "JWT_VERIFICATION_KEY", KEY)
    monkeypatch.setattr(settings, "LISTING_SEARCH_PERMISSION", "listing:search")
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def token(*, permissions: list[str] | None = None, **overrides: Any) -> str:
    claims: dict[str, Any] = {
        "sub": "approved-client",
        "iss": ISSUER,
        "aud": AUDIENCE,
        "exp": datetime.now(UTC) + timedelta(minutes=5),
        "permissions": permissions or [],
    }
    claims.update(overrides)
    return jwt.encode(claims, KEY, algorithm="HS256")


def headers(access_token: str | None = None) -> dict[str, str]:
    value = access_token or token(permissions=["listing:search"])
    return {"Authorization": f"Bearer {value}"}


def test_authorized_search_returns_service_result(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = ListingSearchResult(rule_set_version="spec-004-v1", total=0, listings=())
    monkeypatch.setattr(listing_search, "search_listings", lambda *_args: expected)

    response = TestClient(app).post(
        "/api/v1/listings/search",
        json={"criteria": [], "limit": 10},
        headers=headers(),
    )

    assert response.status_code == 200
    assert response.json() == expected.model_dump(mode="json")


def test_search_requires_distinct_permission(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(listing_search, "search_listings", lambda *_args: pytest.fail("search must not run"))
    response = TestClient(app).post(
        "/api/v1/listings/search",
        json={"criteria": []},
        headers=headers(token(permissions=["listing:screening"])),
    )
    assert response.status_code == 403
    assert response.json() == {"detail": {"code": "AUTH.SEARCH_FORBIDDEN"}}


def test_search_requires_bearer_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(listing_search, "search_listings", lambda *_args: pytest.fail("search must not run"))
    response = TestClient(app).post("/api/v1/listings/search", json={"criteria": []})
    assert response.status_code == 401
    assert response.json() == {"detail": {"code": "AUTH.BEARER_REQUIRED"}}


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (SearchCursorError("invalid search cursor"), 422, "SEARCH.CURSOR_INVALID"),
        (SearchCursorStaleError("search facts changed"), 409, "SEARCH.CURSOR_STALE"),
    ],
)
def test_cursor_errors_are_explicit_api_contracts(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    status_code: int,
    code: str,
) -> None:
    def fail(*_args: object) -> ListingSearchResult:
        raise error

    monkeypatch.setattr(listing_search, "search_listings", fail)
    response = TestClient(app).post(
        "/api/v1/listings/search",
        json={"criteria": [], "cursor": "opaque"},
        headers=headers(),
    )
    assert response.status_code == status_code
    assert response.json()["detail"]["code"] == code

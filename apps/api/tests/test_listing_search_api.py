from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient

from api.config import settings
from api.domain.search import ListingSearchResult
from api.main import app
from api.routes import listing_search
from api.services.search import _location_terms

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

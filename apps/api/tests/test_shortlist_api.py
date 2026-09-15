from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock
from uuid import NAMESPACE_URL, uuid4, uuid5

import jwt
import pytest
from fastapi.testclient import TestClient

from api.config import settings
from api.domain.shortlist import ShortlistItem, ShortlistList
from api.main import app
from api.routes import shortlist as shortlist_route
from api.services.shortlist import ListingNotFoundError, ShortlistService

ISSUER = "https://issuer.example.test"
AUDIENCE = "super-sg-api"
KEY = "test-only-verification-key-with-sufficient-length"
USER_ID = uuid4()
LISTING_ID = uuid4()


@pytest.fixture(autouse=True)
def configured_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "JWT_TRUSTED_ISSUER", ISSUER)
    monkeypatch.setattr(settings, "JWT_TRUSTED_AUDIENCE", AUDIENCE)
    monkeypatch.setattr(settings, "JWT_SIGNATURE_ALGORITHM", "HS256")
    monkeypatch.setattr(settings, "JWT_VERIFICATION_KEY", KEY)
    monkeypatch.setattr(settings, "SHORTLIST_PERMISSION", "shortlist:write")
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def _token(
    *, permissions: list[str] | None = None, **overrides: Any
) -> str:
    claims: dict[str, Any] = {
        "sub": str(USER_ID),
        "iss": ISSUER,
        "aud": AUDIENCE,
        "exp": datetime.now(UTC) + timedelta(minutes=5),
        "permissions": permissions or [],
    }
    claims.update(overrides)
    return jwt.encode(claims, KEY, algorithm="HS256")


def _headers(access_token: str | None = None) -> dict[str, str]:
    value = access_token or _token(permissions=["shortlist:write"])
    return {"Authorization": f"Bearer {value}"}


def _mock_service(
    *,
    add_result: ShortlistItem | None = None,
    remove_result: ShortlistItem | None = None,
    list_result: ShortlistList | None = None,
    add_side_effect: type | None = None,
) -> MagicMock:
    mock = MagicMock(spec=ShortlistService)
    if add_side_effect is not None:
        mock.add.side_effect = add_side_effect
    elif add_result is not None:
        mock.add.return_value = add_result
    if remove_result is not None:
        mock.remove.return_value = remove_result
    if list_result is not None:
        mock.list_for_user.return_value = list_result
    return mock


def _active_item(
    listing_id: Any = LISTING_ID, *, saved: bool = True
) -> ShortlistItem:
    return ShortlistItem(listing_id=listing_id, saved=saved, is_active=True)


def test_add_returns_saved_item() -> None:
    item = _active_item()
    monkey_mock = _mock_service(add_result=item)
    pytest.MonkeyPatch().setattr(
        shortlist_route, "ShortlistService", lambda _s: monkey_mock
    )

    response = TestClient(app).post(
        "/api/v1/shortlist",
        json={"listing_id": str(LISTING_ID)},
        headers=_headers(),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["listing_id"] == str(LISTING_ID)
    assert body["saved"] is True
    assert body["is_active"] is True


def test_add_idempotent_for_duplicate() -> None:
    item = _active_item()
    mock = _mock_service(add_result=item)
    pytest.MonkeyPatch().setattr(
        shortlist_route, "ShortlistService", lambda _s: mock
    )
    client = TestClient(app)
    payload = {"listing_id": str(LISTING_ID)}

    first = client.post("/api/v1/shortlist", json=payload, headers=_headers())
    second = client.post("/api/v1/shortlist", json=payload, headers=_headers())

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()


def test_add_returns_404_for_unknown_listing() -> None:
    mock = _mock_service(add_side_effect=ListingNotFoundError)
    pytest.MonkeyPatch().setattr(
        shortlist_route, "ShortlistService", lambda _s: mock
    )

    response = TestClient(app).post(
        "/api/v1/shortlist",
        json={"listing_id": str(LISTING_ID)},
        headers=_headers(),
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "SHORTLIST.LISTING_NOT_FOUND"


def test_remove_returns_unsaved_item() -> None:
    item = ShortlistItem(
        listing_id=LISTING_ID, saved=False, is_active=True
    )
    mock = _mock_service(remove_result=item)
    pytest.MonkeyPatch().setattr(
        shortlist_route, "ShortlistService", lambda _s: mock
    )

    response = TestClient(app).delete(
        f"/api/v1/shortlist/{LISTING_ID}",
        headers=_headers(),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["listing_id"] == str(LISTING_ID)
    assert body["saved"] is False


def test_remove_is_idempotent_for_absent_entry() -> None:
    item = ShortlistItem(
        listing_id=LISTING_ID, saved=False, is_active=True
    )
    mock = _mock_service(remove_result=item)
    pytest.MonkeyPatch().setattr(
        shortlist_route, "ShortlistService", lambda _s: mock
    )
    client = TestClient(app)

    first = client.delete(
        f"/api/v1/shortlist/{LISTING_ID}", headers=_headers()
    )
    second = client.delete(
        f"/api/v1/shortlist/{LISTING_ID}", headers=_headers()
    )

    assert first.status_code == 200
    assert second.status_code == 200


def test_list_returns_user_items() -> None:
    result = ShortlistList(items=(_active_item(),))
    mock = _mock_service(list_result=result)
    pytest.MonkeyPatch().setattr(
        shortlist_route, "ShortlistService", lambda _s: mock
    )

    response = TestClient(app).get(
        "/api/v1/shortlist", headers=_headers()
    )

    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 1
    assert body["items"][0]["listing_id"] == str(LISTING_ID)
    assert body["items"][0]["saved"] is True


def test_list_returns_empty_for_no_saved() -> None:
    result = ShortlistList(items=())
    mock = _mock_service(list_result=result)
    pytest.MonkeyPatch().setattr(
        shortlist_route, "ShortlistService", lambda _s: mock
    )

    response = TestClient(app).get(
        "/api/v1/shortlist", headers=_headers()
    )

    assert response.status_code == 200
    assert response.json()["items"] == []


def test_add_requires_bearer_token() -> None:
    response = TestClient(app).post(
        "/api/v1/shortlist",
        json={"listing_id": str(LISTING_ID)},
    )
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "AUTH.BEARER_REQUIRED"


def test_add_requires_shortlist_permission() -> None:
    response = TestClient(app).post(
        "/api/v1/shortlist",
        json={"listing_id": str(LISTING_ID)},
        headers=_headers(_token(permissions=["listing:search"])),
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "AUTH.SHORTLIST_FORBIDDEN"


def test_remove_requires_bearer_token() -> None:
    response = TestClient(app).delete(
        f"/api/v1/shortlist/{LISTING_ID}",
    )
    assert response.status_code == 401


def test_list_requires_bearer_token() -> None:
    response = TestClient(app).get("/api/v1/shortlist")
    assert response.status_code == 401


def test_add_rejects_invalid_listing_id_format() -> None:
    response = TestClient(app).post(
        "/api/v1/shortlist",
        json={"listing_id": "not-a-uuid"},
        headers=_headers(),
    )
    assert response.status_code == 422


def test_add_scopes_to_authenticated_user() -> None:
    item = _active_item()
    mock = _mock_service(add_result=item)
    pytest.MonkeyPatch().setattr(
        shortlist_route, "ShortlistService", lambda _s: mock
    )

    TestClient(app).post(
        "/api/v1/shortlist",
        json={"listing_id": str(LISTING_ID)},
        headers=_headers(_token(permissions=["shortlist:write"])),
    )

    call_args = mock.add.call_args
    assert call_args.args[0] == USER_ID or call_args.kwargs.get("user_id") is None
    if call_args.args:
        assert call_args.args[0] == USER_ID


def test_opaque_authenticated_subject_has_stable_shortlist_identity() -> None:
    item = _active_item()
    mock = _mock_service(add_result=item)
    pytest.MonkeyPatch().setattr(
        shortlist_route, "ShortlistService", lambda _s: mock
    )

    response = TestClient(app).post(
        "/api/v1/shortlist",
        json={"listing_id": str(LISTING_ID)},
        headers=_headers(
            _token(permissions=["shortlist:write"], sub="local-admin-uat")
        ),
    )

    assert response.status_code == 200
    assert mock.add.call_args.args[0] == uuid5(
        NAMESPACE_URL, "super-sg:user:local-admin-uat"
    )

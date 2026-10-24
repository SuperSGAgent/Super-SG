from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from api.config import settings
from api.domain.user_auth import GuestClaimResult
from api.main import app
from api.routes import user_auth as user_auth_route
from api.security import auth as auth_module
from api.security.auth import AuthenticatedPrincipal, permissions_for
from api.services.user_auth import GuestAccountService

ISSUER = "https://issuer.example.test"
AUDIENCE = "super-sg-api"
KEY = "test-only-verification-key-with-sufficient-length"


@pytest.fixture(autouse=True)
def configured_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "JWT_TRUSTED_ISSUER", ISSUER)
    monkeypatch.setattr(settings, "JWT_TRUSTED_AUDIENCE", AUDIENCE)
    monkeypatch.setattr(settings, "JWT_SIGNATURE_ALGORITHM", "HS256")
    monkeypatch.setattr(settings, "JWT_VERIFICATION_KEY", KEY)
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def token(subject: str, *, anonymous: bool) -> str:
    return jwt.encode(
        {
            "sub": subject,
            "iss": ISSUER,
            "aud": AUDIENCE,
            "role": "authenticated",
            "is_anonymous": anonymous,
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        KEY,
        algorithm="HS256",
    )


def test_supabase_guest_receives_search_but_not_durable_permissions() -> None:
    permissions = permissions_for(
        AuthenticatedPrincipal(
            subject="guest", claims={"role": "authenticated", "is_anonymous": True}
        )
    )
    assert settings.LISTING_SEARCH_PERMISSION in permissions
    assert settings.SHORTLIST_PERMISSION not in permissions
    assert settings.LISTING_INTAKE_PERMISSION not in permissions


def test_permanent_user_receives_bounded_user_permissions_only() -> None:
    permissions = permissions_for(
        AuthenticatedPrincipal(
            subject="account",
            claims={"role": "authenticated", "is_anonymous": False},
        )
    )
    assert settings.LISTING_SEARCH_PERMISSION in permissions
    assert settings.SHORTLIST_PERMISSION in permissions
    assert settings.LISTING_INTAKE_PERMISSION in permissions
    assert settings.ADMIN_DATA_PERMISSION not in permissions


def test_supabase_asymmetric_token_is_verified_through_trusted_jwks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    private_key = ec.generate_private_key(ec.SECP256R1())
    access_token = jwt.encode(
        {
            "sub": "guest-es256",
            "iss": ISSUER,
            "aud": AUDIENCE,
            "role": "authenticated",
            "is_anonymous": True,
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        private_key,
        algorithm="ES256",
        headers={"kid": "test-key"},
    )

    class SigningKey:
        key = private_key.public_key()

    class JwksClient:
        def __init__(self, url: str, **_kwargs: object):
            assert url == f"{ISSUER}/.well-known/jwks.json"

        def get_signing_key_from_jwt(self, _token: str) -> SigningKey:
            return SigningKey()

    auth_module._jwks_clients.clear()
    monkeypatch.setattr(auth_module, "PyJWKClient", JwksClient)
    principal = auth_module.principal_from_token(access_token)
    assert principal.subject == "guest-es256"


def test_session_profile_distinguishes_guest_and_account() -> None:
    client = TestClient(app)
    guest = client.get(
        "/api/v1/auth/session",
        headers={"Authorization": f"Bearer {token('guest', anonymous=True)}"},
    )
    account = client.get(
        "/api/v1/auth/session",
        headers={"Authorization": f"Bearer {token('account', anonymous=False)}"},
    )
    assert guest.json() == {
        "user_id": "guest",
        "is_guest": True,
        "can_save_history": False,
        "permissions": [settings.LISTING_SEARCH_PERMISSION],
    }
    assert account.json() == {
        "user_id": "account",
        "is_guest": False,
        "can_save_history": True,
        "permissions": sorted(
            [
                settings.LISTING_SEARCH_PERMISSION,
                settings.SHORTLIST_PERMISSION,
                "journey:read",
                "secondhand:read",
                settings.LISTING_INTAKE_PERMISSION,
                settings.LISTING_SCREENING_PERMISSION,
            ]
        ),
    }


@pytest.mark.parametrize(
    "anonymous,metadata,expected",
    [
        (False, {"app_metadata": {"permissions": ["admin:data"]}}, True),
        (
            False,
            {"user_metadata": {"permissions": ["admin:data"], "role": "admin"}},
            False,
        ),
        (False, {"app_metadata": {"role": "admin"}}, False),
        (False, {"app_metadata": {"permissions": "admin:data"}}, False),
        (
            True,
            {
                "app_metadata": {"permissions": ["admin:data"]},
                "permissions": ["admin:data"],
            },
            False,
        ),
    ],
)
def test_signed_session_capabilities_only_explicit_server_metadata(
    anonymous, metadata, expected
):
    claims = (
        jwt.decode(
            token("account", anonymous=anonymous),
            KEY,
            algorithms=["HS256"],
            audience=AUDIENCE,
            issuer=ISSUER,
        )
        | metadata
    )
    signed = jwt.encode(claims, KEY, algorithm="HS256")
    client = TestClient(app)
    response = client.get(
        "/api/v1/auth/session", headers={"Authorization": "Bearer " + signed}
    )
    assert response.status_code == 200
    assert ("admin:data" in response.json()["permissions"]) is expected
    assert "admin:release" not in response.json()["permissions"]
    if not expected:
        denied = client.get(
            "/api/v1/admin/governance/data-quality",
            headers={"Authorization": "Bearer " + signed},
        )
        assert denied.status_code == 403


def test_anonymous_http_without_session_cannot_introspect_permissions():
    assert TestClient(app).get("/api/v1/auth/session").status_code == 401


def test_guest_owner_intake_is_blocked_before_model_or_storage_work() -> None:
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {token('guest', anonymous=True)}"}

    chat = client.post(
        "/api/v1/owner-chat",
        headers=headers,
        json={"messages": [{"role": "user", "content": "I have a room"}]},
    )
    upload = client.post(
        "/api/v1/listing-media",
        headers={
            **headers,
            "X-Upload-Session-Id": "ec9b9fb8-b0cb-4c62-b60f-10d2dcb29e75",
            "X-Filename": "room.jpg",
            "Content-Type": "image/jpeg",
        },
        content=b"not-an-image",
    )
    publish = client.post("/api/v1/owner-listings", headers=headers, json={})

    assert chat.status_code == 403
    assert upload.status_code == 403
    assert publish.status_code == 403
    assert chat.json()["detail"]["code"] == "AUTH.INTAKE_FORBIDDEN"
    assert upload.json()["detail"]["code"] == "AUTH.INTAKE_FORBIDDEN"
    assert publish.json()["detail"]["code"] == "AUTH.INTAKE_FORBIDDEN"


def test_claim_requires_permanent_current_and_anonymous_previous_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime.now(UTC)
    service = MagicMock(spec=GuestAccountService)
    service.claim.return_value = GuestClaimResult(
        guest_user_id="guest",
        account_user_id="account",
        task_count=2,
        claimed_at=now,
    )
    monkeypatch.setattr(
        user_auth_route, "GuestAccountService", lambda _session: service
    )
    client = TestClient(app)

    response = client.post(
        "/api/v1/auth/claim-guest",
        headers={
            "Authorization": f"Bearer {token('account', anonymous=False)}",
            "X-Guest-Token": token("guest", anonymous=True),
        },
    )

    assert response.status_code == 200
    assert response.json()["task_count"] == 2
    service.claim.assert_called_once_with(
        guest_user_id="guest", account_user_id="account"
    )

    rejected = client.post(
        "/api/v1/auth/claim-guest",
        headers={
            "Authorization": f"Bearer {token('account', anonymous=False)}",
            "X-Guest-Token": token("other-account", anonymous=False),
        },
    )
    assert rejected.status_code == 403
    assert rejected.json()["detail"]["code"] == "AUTH.GUEST_TOKEN_REQUIRED"

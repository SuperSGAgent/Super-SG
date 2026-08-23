from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
import pytest
from fastapi.testclient import TestClient

from api.config import settings
from api.domain.normalization import (
    IdentitySelection,
    NormalizeListingResult,
    OverallOutcome,
    RawListingFields,
    ValidationIssue,
    normalize_fields,
)
from api.main import app
from api.routes import listing_intake

ISSUER = "https://issuer.example.test"
AUDIENCE = "super-sg-api"
KEY = "test-only-verification-key-with-sufficient-length"
SOURCE_ID = UUID("10000000-0000-0000-0000-000000000001")


class RecordingSession:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1


@pytest.fixture(autouse=True)
def configured_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "JWT_TRUSTED_ISSUER", ISSUER)
    monkeypatch.setattr(settings, "JWT_TRUSTED_AUDIENCE", AUDIENCE)
    monkeypatch.setattr(settings, "JWT_SIGNATURE_ALGORITHM", "HS256")
    monkeypatch.setattr(settings, "JWT_VERIFICATION_KEY", KEY)
    monkeypatch.setattr(settings, "LISTING_INTAKE_PERMISSION", "listing:intake")
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def token(*, permissions: list[str] | None = None, **overrides: Any) -> str:
    now = datetime.now(UTC)
    claims: dict[str, Any] = {
        "sub": "approved-client",
        "iss": ISSUER,
        "aud": AUDIENCE,
        "exp": now + timedelta(minutes=5),
        "permissions": permissions or [],
    }
    claims.update(overrides)
    return jwt.encode(claims, KEY, algorithm="HS256")


def headers(access_token: str | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token or token(permissions=['listing:intake'])}"}


def payload() -> dict[str, Any]:
    return {
        "source_id": str(SOURCE_ID),
        "source_provenance": "approved",
        "external_listing_id": "listing-1",
        "observed_at": "2026-08-23T10:00:00Z",
        "fields": {"property_address": "1 Marina Way", "monthly_rent_sgd": 4200},
    }


def result(outcome: OverallOutcome) -> NormalizeListingResult:
    recorded = outcome == OverallOutcome.RECORDED
    return NormalizeListingResult(
        outcome=outcome,
        source_id=SOURCE_ID,
        source_provenance="approved",
        observation_id=(
            UUID("50000000-0000-0000-0000-000000000001") if recorded else None
        ),
        normalization=normalize_fields(
            RawListingFields(
                property_address="1 Marina Way", monthly_rent_sgd=4200
            ),
            approved_source_contract=True,
        ),
        identity=IdentitySelection(
            property_id=UUID("20000000-0000-0000-0000-000000000001")
            if recorded
            else None,
            unit_id=UUID("30000000-0000-0000-0000-000000000001")
            if recorded
            else None,
            listing_id=UUID("40000000-0000-0000-0000-000000000001")
            if recorded
            else None,
            property_decision="created" if recorded else "none",
            unit_decision="created" if recorded else "none",
            listing_decision="created" if recorded else "none",
        ),
        request_issues=()
        if recorded
        else (ValidationIssue(code="SOURCE.NOT_FOUND"),),
    )


def install_session(session: RecordingSession) -> None:
    app.dependency_overrides[listing_intake.intake_session] = lambda: session


def test_missing_token_prevents_business_and_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = False

    def forbidden(*_args: Any) -> None:
        nonlocal called
        called = True

    monkeypatch.setattr(listing_intake, "normalize_single_listing", forbidden)
    response = TestClient(app).post("/api/v1/listings/intake", json=payload())

    assert response.status_code == 401
    assert response.json() == {"detail": {"code": "AUTH.BEARER_REQUIRED"}}
    assert called is False


@pytest.mark.parametrize(
    "access_token",
    [
        "not-a-jwt",
        token(permissions=["listing:intake"], exp=datetime.now(UTC) - timedelta(minutes=1)),
        token(permissions=["listing:intake"], iss="https://wrong.example.test"),
        token(permissions=["listing:intake"], aud="wrong-audience"),
    ],
)
def test_invalid_tokens_are_rejected(access_token: str) -> None:
    response = TestClient(app).post(
        "/api/v1/listings/intake", json=payload(), headers=headers(access_token)
    )

    assert response.status_code == 401
    assert response.json() == {"detail": {"code": "AUTH.INVALID_TOKEN"}}


def test_authenticated_client_requires_explicit_permission() -> None:
    response = TestClient(app).post(
        "/api/v1/listings/intake", json=payload(), headers=headers(token())
    )
    assert response.status_code == 403
    assert response.json() == {"detail": {"code": "AUTH.INTAKE_FORBIDDEN"}}


def test_missing_verification_configuration_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "JWT_VERIFICATION_KEY", "")
    response = TestClient(app).post(
        "/api/v1/listings/intake", json=payload(), headers=headers()
    )
    assert response.status_code == 503
    assert response.json() == {
        "detail": {"code": "AUTH.VERIFICATION_UNAVAILABLE"}
    }


@pytest.mark.parametrize("body", [[], [payload()], {"listings": [payload(), payload()]}])
def test_batch_shapes_are_bounded_and_never_normalized(
    body: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        listing_intake,
        "normalize_single_listing",
        lambda *_args: pytest.fail("normalizer must not be called"),
    )
    response = TestClient(app).post(
        "/api/v1/listings/intake", json=body, headers=headers()
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "REQUEST.INVALID"
    assert "1 Marina Way" not in response.text


def test_recorded_result_is_preserved_and_committed_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = RecordingSession()
    expected = result(OverallOutcome.RECORDED)
    install_session(session)
    monkeypatch.setattr(
        listing_intake, "normalize_single_listing", lambda *_args: expected
    )

    response = TestClient(app).post(
        "/api/v1/listings/intake", json=payload(), headers=headers()
    )
    assert response.status_code == 200
    assert response.json() == expected.model_dump(mode="json")
    assert session.commits == 1
    assert session.rollbacks == 0


def test_rejected_result_is_preserved_and_rolled_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = RecordingSession()
    expected = result(OverallOutcome.REJECTED)
    install_session(session)
    monkeypatch.setattr(
        listing_intake, "normalize_single_listing", lambda *_args: expected
    )

    response = TestClient(app).post(
        "/api/v1/listings/intake", json=payload(), headers=headers()
    )
    assert response.status_code == 200
    assert response.json() == expected.model_dump(mode="json")
    assert session.commits == 0
    assert session.rollbacks == 1


def test_unexpected_failure_is_bounded_and_rolls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = RecordingSession()
    install_session(session)
    monkeypatch.setattr(
        listing_intake,
        "normalize_single_listing",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("secret SQL token")),
    )
    response = TestClient(app).post(
        "/api/v1/listings/intake", json=payload(), headers=headers()
    )
    assert response.status_code == 500
    assert response.json() == {"detail": {"code": "INTAKE.INTERNAL_ERROR"}}
    assert "secret SQL token" not in response.text
    assert session.commits == 0
    assert session.rollbacks == 1

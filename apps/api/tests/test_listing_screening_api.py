from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from api.config import settings
from api.domain.normalization import FieldStatus
from api.domain.screening import (
    CriterionKind,
    ListingSnapshot,
    ScreeningCriterion,
    ScreeningEvidence,
    ScreenListingRequest,
    evaluate_listing_screening,
)
from api.main import app
from api.routes import listing_screening

ISSUER = "https://issuer.example.test"
AUDIENCE = "super-sg-api"
KEY = "test-only-verification-key-with-sufficient-length"
LISTING_ID = UUID("40000000-0000-0000-0000-000000000001")
OBSERVATION_ID = UUID("50000000-0000-0000-0000-000000000001")


class RecordingSession:
    def __init__(self) -> None:
        self.rollbacks = 0
        self.commits = 0

    def rollback(self) -> None:
        self.rollbacks += 1

    def commit(self) -> None:
        self.commits += 1


@pytest.fixture(autouse=True)
def configured_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "JWT_TRUSTED_ISSUER", ISSUER)
    monkeypatch.setattr(settings, "JWT_TRUSTED_AUDIENCE", AUDIENCE)
    monkeypatch.setattr(settings, "JWT_SIGNATURE_ALGORITHM", "HS256")
    monkeypatch.setattr(settings, "JWT_VERIFICATION_KEY", KEY)
    monkeypatch.setattr(
        settings, "LISTING_SCREENING_PERMISSION", "listing:screening"
    )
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
    value = access_token or token(permissions=["listing:screening"])
    return {"Authorization": f"Bearer {value}"}


def payload() -> dict[str, Any]:
    return {
        "listing_id": str(LISTING_ID),
        "observation_id": str(OBSERVATION_ID),
        "criteria": [
            {
                "criterion_id": "rent",
                "kind": "HARD",
                "type": "maximum_monthly_rent_sgd",
                "target": 4200,
            },
            {
                "criterion_id": "vibe",
                "kind": "SOFT",
                "type": "neighborhood_vibe",
                "target": "quiet",
            },
        ],
        "rule_set_version": "spec-004-v1",
    }


def expected_result():
    request = ScreenListingRequest.model_validate(payload())
    snapshot = ListingSnapshot(
        listing_id=LISTING_ID,
        observation_id=OBSERVATION_ID,
        evidence={
            "monthly_rent_sgd": ScreeningEvidence(
                field="monthly_rent_sgd",
                normalized_value=Decimal("4000.00"),
                field_status=FieldStatus.PRESENT,
                normalization_provenance_reference="rent.normalization.v1",
            )
        },
    )
    return evaluate_listing_screening(request, snapshot)


def install_session(session: RecordingSession) -> None:
    app.dependency_overrides[listing_screening.screening_session] = lambda: session


def test_authorized_result_is_preserved_and_read_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = RecordingSession()
    expected = expected_result()
    install_session(session)
    monkeypatch.setattr(
        listing_screening, "screen_single_listing", lambda *_args: expected
    )

    response = TestClient(app).post(
        "/api/v1/listings/screen", json=payload(), headers=headers()
    )

    assert response.status_code == 200
    assert response.json() == expected.model_dump(mode="json")
    assert session.rollbacks == 1
    assert session.commits == 0


@pytest.mark.parametrize(
    ("access_token", "status_code", "code"),
    [
        (None, 401, "AUTH.BEARER_REQUIRED"),
        ("not-a-jwt", 401, "AUTH.INVALID_TOKEN"),
        (
            token(exp=datetime.now(UTC) - timedelta(minutes=1)),
            401,
            "AUTH.INVALID_TOKEN",
        ),
        (token(iss="https://wrong.example.test"), 401, "AUTH.INVALID_TOKEN"),
        (token(aud="wrong-audience"), 401, "AUTH.INVALID_TOKEN"),
    ],
)
def test_authentication_failure_precedes_screening(
    access_token: str | None,
    status_code: int,
    code: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        listing_screening,
        "screen_single_listing",
        lambda *_args: pytest.fail("screening must not run"),
    )
    request_headers = {} if access_token is None else headers(access_token)
    response = TestClient(app).post(
        "/api/v1/listings/screen", json=payload(), headers=request_headers
    )
    assert response.status_code == status_code
    assert response.json() == {"detail": {"code": code}}


@pytest.mark.parametrize("permissions", [[], ["listing:intake"]])
def test_distinct_screening_permission_is_required(
    permissions: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        listing_screening,
        "screen_single_listing",
        lambda *_args: pytest.fail("screening must not run"),
    )
    response = TestClient(app).post(
        "/api/v1/listings/screen",
        json=payload(),
        headers=headers(token(permissions=permissions)),
    )
    assert response.status_code == 403
    assert response.json() == {"detail": {"code": "AUTH.SCREENING_FORBIDDEN"}}


def test_missing_verification_configuration_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "JWT_VERIFICATION_KEY", "")
    response = TestClient(app).post(
        "/api/v1/listings/screen", json=payload(), headers=headers()
    )
    assert response.status_code == 503
    assert response.json() == {
        "detail": {"code": "AUTH.VERIFICATION_UNAVAILABLE"}
    }


@pytest.mark.parametrize(
    "body",
    [
        [],
        [payload()],
        {"requests": [payload(), payload()]},
        {**payload(), "snapshot": {"monthly_rent_sgd": 1}},
        {**payload(), "normalized_values": {"monthly_rent_sgd": 1}},
        {**payload(), "criteria": [payload()["criteria"][0]] * 2},
        {**payload(), "rule_set_version": "spec-004-v2"},
    ],
)
def test_invalid_or_expanded_input_is_rejected_without_screening(
    body: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        listing_screening,
        "screen_single_listing",
        lambda *_args: pytest.fail("screening must not run"),
    )
    response = TestClient(app).post(
        "/api/v1/listings/screen", json=body, headers=headers()
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "REQUEST.INVALID"
    assert "4000" not in response.text


@pytest.mark.parametrize(
    "message", ["listing not found", "observation not found for requested listing"]
)
def test_missing_or_mismatched_snapshot_has_one_bounded_error(
    message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = RecordingSession()
    install_session(session)
    monkeypatch.setattr(
        listing_screening,
        "screen_single_listing",
        lambda *_args: (_ for _ in ()).throw(ValueError(message)),
    )
    response = TestClient(app).post(
        "/api/v1/listings/screen", json=payload(), headers=headers()
    )
    assert response.status_code == 404
    assert response.json() == {
        "detail": {"code": "SCREENING.SNAPSHOT_NOT_FOUND"}
    }
    assert session.rollbacks == 1
    assert session.commits == 0


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (SQLAlchemyError("secret SQL"), "SCREENING.READ_FAILED"),
        (RuntimeError("secret token and stack"), "SCREENING.INTERNAL_ERROR"),
    ],
)
def test_server_failures_are_bounded_and_read_only(
    failure: Exception, code: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = RecordingSession()
    install_session(session)
    monkeypatch.setattr(
        listing_screening,
        "screen_single_listing",
        lambda *_args: (_ for _ in ()).throw(failure),
    )
    response = TestClient(app).post(
        "/api/v1/listings/screen", json=payload(), headers=headers()
    )
    assert response.status_code == 500
    assert response.json() == {"detail": {"code": code}}
    assert "secret" not in response.text
    assert session.rollbacks == 1
    assert session.commits == 0


def test_repeated_request_has_identical_complete_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = expected_result()
    install_session(RecordingSession())
    monkeypatch.setattr(
        listing_screening, "screen_single_listing", lambda *_args: expected
    )
    client = TestClient(app)
    first = client.post("/api/v1/listings/screen", json=payload(), headers=headers())
    second = client.post("/api/v1/listings/screen", json=payload(), headers=headers())
    assert first.status_code == second.status_code == 200
    assert first.content == second.content

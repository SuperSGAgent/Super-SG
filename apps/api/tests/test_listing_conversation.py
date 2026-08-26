from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from api.config import settings
from api.domain.conversation import (
    ConversationTurnRequest,
    DraftListing,
    ExtractionEnvelope,
)
from api.domain.normalization import (
    IdentitySelection,
    NormalizeListingResult,
    OverallOutcome,
    RawListingFields,
    normalize_fields,
)
from api.main import app
from api.providers.extraction import (
    ProviderRequestError,
    _canonicalize_extraction_payload,
)
from api.routes import listing_conversation
from api.services import conversation

CONVERSATION_ID = UUID("90000000-0000-0000-0000-000000000001")


@pytest.fixture(autouse=True)
def configured_draft_signing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "CONVERSATION_DRAFT_SIGNING_KEY", "test-only-draft-signing-key")


class FakeProvider:
    def __init__(self, *outputs: ExtractionEnvelope) -> None:
        self.outputs = iter(outputs)

    def extract(self, _message: str) -> ExtractionEnvelope:
        return next(self.outputs)


class Session:
    def rollback(self) -> None: pass

    def commit(self) -> None: pass


def turn(message: str, provider: FakeProvider, draft: DraftListing | None = None, *, revision: int = 1, confirm: bool = False):
    return conversation.process_turn(Session(), ConversationTurnRequest(conversation_id=CONVERSATION_ID, turn_revision=revision, message=message, draft=draft, confirm=confirm), provider)


def test_first_turn_extracts_and_requests_missing_required_field() -> None:
    response = turn("rent", FakeProvider(ExtractionEnvelope(updates={"monthly_rent_sgd": {"amount": 3200, "currency": "SGD", "period": "month"}})))
    assert response.action == "FOLLOW_UP"
    assert response.question == "What is the full property address or location?"
    assert response.draft.statuses["monthly_rent_sgd"].value == "PRESENT"


def test_multi_turn_merge_and_correction_preserve_previous_values() -> None:
    first = turn("first", FakeProvider(ExtractionEnvelope(updates={"property_address": "Tampines", "monthly_rent_sgd": {"amount": 3200, "currency": "SGD", "period": "month"}, "bedrooms": 2})))
    assert first.action == "CONFIRMATION"
    second = turn("correct", FakeProvider(ExtractionEnvelope(updates={"monthly_rent_sgd": {"amount": 3300, "currency": "SGD", "period": "month"}, "bathrooms": 2})), first.draft, revision=2)
    assert second.draft.values["property_address"] == "Tampines"
    assert second.draft.values["monthly_rent_sgd"]["amount"] == 3300
    assert second.draft.field_sources["monthly_rent_sgd"] == 2


def test_ambiguous_and_invalid_values_never_become_present() -> None:
    ambiguous = turn("unclear", FakeProvider(ExtractionEnvelope(updates={"property_address": "Tampines", "monthly_rent_sgd": 3200}, ambiguous_fields={"monthly_rent_sgd": "currency and period missing"})))
    assert ambiguous.action == "FOLLOW_UP"
    assert ambiguous.draft.statuses["monthly_rent_sgd"].value == "AMBIGUOUS"
    invalid = turn("bad", FakeProvider(ExtractionEnvelope(updates={"property_address": "Tampines", "monthly_rent_sgd": {"amount": -1, "currency": "SGD", "period": "month"}})))
    assert invalid.draft.statuses["monthly_rent_sgd"].value == "INVALID"


def test_explicit_confirmation_persists_only_after_required_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "CONVERSATIONAL_INTAKE_SOURCE_ID", "10000000-0000-0000-0000-000000000001")
    result = NormalizeListingResult(
        outcome=OverallOutcome.RECORDED,
        source_id=UUID("10000000-0000-0000-0000-000000000001"),
        source_provenance="user_provided",
        observation_id=UUID("50000000-0000-0000-0000-000000000001"),
        normalization=normalize_fields(RawListingFields(property_address="Tampines", monthly_rent_sgd={"amount": 3200, "currency": "SGD", "period": "month"}), approved_source_contract=False),
        identity=IdentitySelection(listing_id=UUID("40000000-0000-0000-0000-000000000001"), listing_decision="created"),
    )
    called = False

    def persist(*_args):
        nonlocal called
        called = True
        return result

    monkeypatch.setattr(conversation, "normalize_single_listing", persist)
    provider = FakeProvider(ExtractionEnvelope(updates={"property_address": "Tampines", "monthly_rent_sgd": {"amount": 3200, "currency": "SGD", "period": "month"}}))
    response = turn("保存", provider)
    assert response.action == "SAVED"
    assert called is True


def test_stale_revision_is_rejected_without_provider_call() -> None:
    draft = DraftListing(conversation_id=CONVERSATION_ID, revision=2)
    provider = FakeProvider()
    with pytest.raises(ValueError, match="stale"):
        turn("replay", provider, draft, revision=2)


def test_conversation_endpoint_requires_intake_permission(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "JWT_TRUSTED_ISSUER", "https://issuer.example.test")
    monkeypatch.setattr(settings, "JWT_TRUSTED_AUDIENCE", "super-sg-api")
    monkeypatch.setattr(settings, "JWT_SIGNATURE_ALGORITHM", "HS256")
    monkeypatch.setattr(settings, "JWT_VERIFICATION_KEY", "test-only-verification-key-with-sufficient-length")
    response = TestClient(app).post("/api/v1/listings/conversation", json={"conversation_id": str(CONVERSATION_ID), "turn_revision": 1, "message": "Tampines"})
    assert response.status_code == 401
    assert response.json() == {"detail": {"code": "AUTH.BEARER_REQUIRED"}}


def test_provider_failure_is_bounded_before_persistence(monkeypatch: pytest.MonkeyPatch) -> None:
    class FailingProvider:
        def extract(self, _message: str) -> ExtractionEnvelope:
            raise ProviderRequestError("timeout")

    monkeypatch.setattr(settings, "JWT_TRUSTED_ISSUER", "https://issuer.example.test")
    monkeypatch.setattr(settings, "JWT_TRUSTED_AUDIENCE", "super-sg-api")
    monkeypatch.setattr(settings, "JWT_SIGNATURE_ALGORITHM", "HS256")
    monkeypatch.setattr(settings, "JWT_VERIFICATION_KEY", "test-only-verification-key-with-sufficient-length")
    monkeypatch.setattr(listing_conversation, "configured_extraction_provider", lambda: FailingProvider())
    app.dependency_overrides[listing_conversation.conversation_session] = lambda: Session()
    try:
        from datetime import UTC, datetime, timedelta

        import jwt
        token = jwt.encode({"sub": "client", "iss": "https://issuer.example.test", "aud": "super-sg-api", "exp": datetime.now(UTC) + timedelta(minutes=5), "permissions": ["listing:intake"]}, "test-only-verification-key-with-sufficient-length", algorithm="HS256")
        response = TestClient(app).post("/api/v1/listings/conversation", headers={"Authorization": f"Bearer {token}"}, json={"conversation_id": str(CONVERSATION_ID), "turn_revision": 1, "message": "Tampines"})
        assert response.status_code == 503
        assert response.json() == {"detail": {"code": "CONVERSATION.PROVIDER_UNAVAILABLE"}}
    finally:
        app.dependency_overrides.clear()


def test_provider_aliases_are_canonicalized_at_boundary() -> None:
    payload = _canonicalize_extraction_payload({
        "updates": {"location": "Tampines", "bedroom_count": 2, "furnished": True},
        "ambiguous_fields": {"location": "confirm the full address"},
        "invalid_fields": {},
    })
    assert payload == {
        "updates": {"property_address": "Tampines", "bedrooms": 2, "furnished_status": True},
        "ambiguous_fields": {"property_address": "confirm the full address"},
        "invalid_fields": {},
    }


def test_provider_alias_collision_is_rejected() -> None:
    with pytest.raises(ValueError, match="conflicting provider fields"):
        _canonicalize_extraction_payload({
            "updates": {"location": "Tampines", "property_address": "Singapore"},
        })

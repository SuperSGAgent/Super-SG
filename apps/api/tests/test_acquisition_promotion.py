from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

from api.acquisition import service
from api.acquisition.service import PromotionService
from api.domain.normalization import OverallOutcome


class FakeRepository:
    def __init__(self) -> None:
        self.session = object()
        self.calls: list[tuple[str, object]] = []

    def review_candidate(self, item_id: str, revision_id: str | None):
        self.calls.append(("candidate", (item_id, revision_id)))
        return {
            "item_id": item_id,
            "revision_id": "00000000-0000-0000-0000-000000000002",
            "listing_source_id": "00000000-0000-0000-0000-000000000003",
            "external_id": "SG-1001",
            "source_url": "https://www.shichengzufang.com/house/SG-1001.html",
            "observed_at": datetime(2026, 9, 7, tzinfo=UTC),
            "raw_bucket": "acquisition-staging",
            "raw_path": "raw/evidence.html",
            "raw_sha256": "a" * 64,
            "raw_byte_size": 123,
            "raw_content_type": "text/html",
            "review_reason": "material_change",
            "core_listing_id": None,
            "parsed_payload": {
                "title": "Two bedroom home",
                "address": "1 Example Road",
                "asking_rent": "4500",
                "currency": "SGD",
                "bedrooms": 2,
                "area_sqft": "850",
                "description": "Near transit",
                "availability_text": "Immediate",
                "max_occupants": 2,
                "property_type": "hdb_block",
                "furnishing": "furnished",
            },
            "media": [{"position": 0, "status": "staged"}],
        }

    def mark_media_promoted(self, revision_id: str) -> None:
        self.calls.append(("media", revision_id))

    def record_promotion(self, **values) -> None:
        self.calls.append(("decision", values))


def test_approval_uses_normalization_then_media_then_audit(monkeypatch) -> None:
    repository = FakeRepository()
    listing_id = UUID("00000000-0000-0000-0000-000000000004")
    observation_id = UUID("00000000-0000-0000-0000-000000000005")
    normalized_requests = []

    def normalize(_session, request, *, evidence, metadata_extensions):
        normalized_requests.append(request)
        assert evidence["raw_storage_path"] == "raw/evidence.html"
        assert metadata_extensions == {"source_details": {}, "source_evidence": {}}
        return SimpleNamespace(
            outcome=OverallOutcome.RECORDED,
            identity=SimpleNamespace(listing_id=listing_id),
            observation_id=observation_id,
        )

    def promote(_session, promoted_listing_id, media):
        repository.calls.append(("core_media", (promoted_listing_id, media)))
        return [{"position": 0}]

    monkeypatch.setattr(service, "normalize_single_listing", normalize)
    monkeypatch.setattr(service, "promote_listing_media", promote)

    result = PromotionService(repository).approve(
        "00000000-0000-0000-0000-000000000001", "reviewer-1"
    )

    request = normalized_requests[0]
    assert request.source_provenance == "approved"
    assert request.external_listing_id == "SG-1001"
    assert request.fields.property_address == "1 Example Road"
    assert request.fields.monthly_rent_sgd.amount == "4500"
    assert request.fields.availability_text == "Immediate"
    assert request.fields.max_occupants == 2
    assert request.fields.property_type == "hdb_block"
    assert request.fields.furnished_status == "furnished"
    assert result == {
        "item_id": "00000000-0000-0000-0000-000000000001",
        "status": "approved",
        "promotion_listing_id": str(listing_id),
    }
    assert [name for name, _value in repository.calls] == [
        "candidate",
        "core_media",
        "media",
        "decision",
    ]
    decision = repository.calls[-1][1]
    assert decision["decision"] == "approved"
    assert decision["reviewer"] == "reviewer-1"


def test_approval_does_not_pass_contact_data_to_normalization(monkeypatch) -> None:
    repository = FakeRepository()
    candidate = repository.review_candidate("item", None)
    candidate["contact_payload"] = {"phone": "+65 6000 0000"}
    repository.review_candidate = lambda *_args: candidate
    captured = []

    def rejected(_session, request, *, evidence, metadata_extensions):
        captured.append(request.model_dump(mode="json"))
        return SimpleNamespace(
            outcome=OverallOutcome.REJECTED,
            identity=SimpleNamespace(listing_id=None),
            request_issues=(),
            normalization=SimpleNamespace(issues=()),
        )

    monkeypatch.setattr(service, "normalize_single_listing", rejected)

    try:
        PromotionService(repository).approve("item", "reviewer")
    except ValueError:
        pass
    else:  # pragma: no cover - rejection must fail closed
        raise AssertionError("rejected normalization was promoted")

    assert "contact" not in str(captured[0]).lower()
    assert "+65 6000 0000" not in str(captured[0])

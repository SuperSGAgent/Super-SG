from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from api.domain.listings import (
    ListingCreate,
    ListingSourceCreate,
    ObservationCreate,
    PropertyCreate,
)


def test_property_requires_name_and_address_or_postal_code() -> None:
    with pytest.raises(ValidationError):
        PropertyCreate(name="Parc Esta")

    property_data = PropertyCreate(name="Parc Esta", postal_code="400900")
    assert property_data.address is None


def test_unresolved_listing_preserves_unknowns() -> None:
    listing = ListingCreate(source_id=uuid4())
    observation = ObservationCreate(observed_at=datetime(2026, 8, 22))  # noqa: DTZ001

    assert listing.unit_id is None
    assert observation.bathrooms is None
    assert observation.currency is None
    assert observation.available_from is None
    assert observation.status is None
    assert observation.observed_at.tzinfo is UTC


def test_property_portal_source_requires_platform() -> None:
    with pytest.raises(ValidationError):
        ListingSourceCreate(source_type="property_portal", name="Portal")


def test_zero_bedrooms_is_distinct_from_unknown() -> None:
    observed_at = datetime.now(UTC)
    assert ObservationCreate(observed_at=observed_at).bedrooms is None
    assert ObservationCreate(observed_at=observed_at, bedrooms=0).bedrooms == 0


def test_money_and_currency_validation() -> None:
    observed_at = datetime.now(UTC)
    with pytest.raises(ValidationError):
        ObservationCreate(observed_at=observed_at, asking_rent=Decimal(-1))
    with pytest.raises(ValidationError):
        ObservationCreate(observed_at=observed_at, currency="sgd")


def test_inline_provenance_requires_hash_and_respects_size_limit() -> None:
    observed_at = datetime.now(UTC)
    digest = "a" * 64
    valid = ObservationCreate(
        observed_at=observed_at,
        raw_inline_payload={"rent": 4500},
        raw_content_sha256=digest,
        raw_byte_size=14,
    )
    assert valid.raw_content_sha256 == digest

    with pytest.raises(ValidationError):
        ObservationCreate(
            observed_at=observed_at,
            raw_inline_payload={"rent": 4500},
            raw_byte_size=14,
        )
    with pytest.raises(ValidationError):
        ObservationCreate(
            observed_at=observed_at,
            raw_inline_payload={},
            raw_content_sha256=digest,
            raw_byte_size=262145,
        )


def test_remote_provenance_is_complete_and_exclusive() -> None:
    observed_at = datetime.now(UTC)
    fields = {
        "raw_storage_bucket": "listing-raw",
        "raw_storage_path": "source/capture.json",
        "raw_content_sha256": "b" * 64,
        "raw_content_type": "application/json",
        "raw_byte_size": 300000,
    }
    assert ObservationCreate(observed_at=observed_at, **fields).raw_storage_path
    with pytest.raises(ValidationError):
        ObservationCreate(
            observed_at=observed_at,
            raw_inline_payload={},
            **fields,
        )

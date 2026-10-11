from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from api.domain.owner_listing import FinalizeRequest, OwnerListingDraft, content_digest
from api.services.owner_listings import assess_owner_draft


def draft(**changes):
    return {
        "address": "18 Example Road #02-11",
        "monthly_rent_sgd": 2400,
        "rental_mode": "whole_unit",
        **changes,
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("address", "   "),
        ("address", "a" * 501),
        ("monthly_rent_sgd", 0),
        ("monthly_rent_sgd", -1),
        ("monthly_rent_sgd", True),
        ("monthly_rent_sgd", "NaN"),
        ("monthly_rent_sgd", "Infinity"),
        ("monthly_rent_sgd", "99999999999"),
        ("monthly_rent_sgd", "2400.001"),
        ("bedrooms", True),
        ("bedrooms", 1.5),
        ("bedrooms", 32768),
        ("bathrooms", "1.11"),
        ("bathrooms", 100),
        ("area_sqft", "999999999"),
        ("area_sqft", "500.001"),
        ("property_type", "invented"),
        ("furnishing", "maybe"),
        ("rental_mode", "room"),
        ("available_from", 1720000000),
        ("available_from", "2026-99-99"),
        ("description", "a" * 4001),
        ("title", "a" * 201),
        ("lease_term", "a" * 501),
        ("extra", "bad"),
    ],
)
def test_invalid_supplied_field_is_rejected(field, value):
    with pytest.raises(ValidationError):
        OwnerListingDraft.model_validate(draft(**{field: value}))


def test_optional_facts_remain_unknown_and_title_uses_confirmed_address():
    value = OwnerListingDraft.model_validate(draft())
    assert value.title == value.address
    assert value.bedrooms is value.bathrooms is value.area_sqft is None
    assert value.lease_term is value.property_type is value.furnishing is None
    assert value.raw_fields().monthly_rent_sgd.amount == Decimal(2400)


def test_readiness_depends_on_facts_and_invalid_optional_values_do_not_disappear():
    partial, issues = assess_owner_draft({"address": "Known address"})
    assert partial.address == "Known address"
    assert {issue.field for issue in issues} == {"monthly_rent_sgd", "rental_mode"}
    invalid, issues = assess_owner_draft(draft(bathrooms=-1))
    assert invalid is None
    assert issues[0].field == "bathrooms"
    complete, issues = assess_owner_draft(draft())
    assert complete and not issues


def test_request_validation_rejects_duplicate_media_ids_and_extra_fields():
    media = uuid4()
    with pytest.raises(ValidationError):
        FinalizeRequest(
            upload_session_id=uuid4(), media_ids=[media, media], listing=draft()
        )
    with pytest.raises(ValidationError):
        FinalizeRequest(
            upload_session_id=uuid4(),
            media_ids=[media],
            listing=draft(),
            owner="someone-else",
        )


def test_digest_normalizes_representations_but_preserves_semantics_and_media_order():
    assert content_digest(
        {"rent": Decimal("2400.00"), "text": " cafe\u0301  road "}
    ) == content_digest({"rent": Decimal(2400), "text": "café road"})
    assert content_digest(draft(address="#02-11")) != content_digest(
        draft(address="#0211")
    )
    assert content_digest(["image-a", "image-b"]) != content_digest(
        ["image-b", "image-a"]
    )

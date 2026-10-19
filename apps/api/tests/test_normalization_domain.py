from datetime import UTC, datetime
from decimal import Decimal

from api.domain.normalization import (
    FieldStatus,
    RawArea,
    RawListingFields,
    RawRent,
    normalize_fields,
)


def test_complete_input_is_deterministic_and_traceable() -> None:
    raw = RawListingFields(
        property_address="  1 Example Road  ",
        unit_text=" #12-34 ",
        monthly_rent_sgd=RawRent(
            amount="4500.00", currency="sgd", period="monthly"
        ),
        bedrooms="2",
        bathrooms="1.5",
        floor_area_sqft=RawArea(value="850", unit="sq ft"),
        furnished_status="Fully furnished",
        availability_date="2026-09-01",
        availability_text="Immediate",
        max_occupants=2,
        landlord_resident=False,
        two_occupants_allowed=True,
        two_occupant_rent_sgd=RawRent(amount="4700", currency="SGD", period="month"),
        utilities_included=True,
        cooking_allowed=False,
        private_bathroom=True,
        property_type="HDB",
        listing_url="HTTPS://example.test/listing#tracking",
        title=" Home ",
        description=" Description ",
    )

    first = normalize_fields(raw, approved_source_contract=False)
    second = normalize_fields(raw, approved_source_contract=False)

    assert first == second
    assert all(result.status == FieldStatus.PRESENT for result in first.fields.values())
    assert first.fields["property_address"].value == "1 Example Road"
    assert first.fields["monthly_rent_sgd"].value == Decimal("4500.00")
    assert first.fields["landlord_resident"].value is False
    assert first.fields["two_occupants_allowed"].value is True
    assert first.fields["two_occupant_rent_sgd"].value == Decimal(4700)
    assert first.fields["listing_url"].value == "https://example.test/listing"
    assert first.issues == ()
    assert all(result.source_fields for result in first.fields.values())
    assert all(result.rule_id.endswith(".v1") for result in first.fields.values())


def test_missing_optional_fields_are_explicit() -> None:
    result = normalize_fields(
        RawListingFields(property_address="1 Example Road"),
        approved_source_contract=False,
    )

    assert tuple(result.fields) == (
        "property_address",
        "unit_text",
        "monthly_rent_sgd",
        "bedrooms",
        "bathrooms",
        "floor_area_sqft",
        "furnished_status",
        "availability_date",
        "availability_text",
        "max_occupants",
        "landlord_resident",
        "two_occupants_allowed",
        "two_occupant_rent_sgd",
        "utilities_included",
        "cooking_allowed",
        "private_bathroom",
        "property_type",
        "listing_url",
        "title",
        "description",
    )
    assert result.fields["bathrooms"].status == FieldStatus.MISSING
    assert result.fields["furnished_status"].status == FieldStatus.MISSING
    assert result.fields["availability_date"].status == FieldStatus.MISSING
    assert result.fields["max_occupants"].status == FieldStatus.MISSING
    assert result.fields["two_occupants_allowed"].status == FieldStatus.MISSING
    assert result.fields["property_type"].status == FieldStatus.MISSING


def test_units_are_never_silently_inferred_for_user_input() -> None:
    result = normalize_fields(
        RawListingFields(monthly_rent_sgd="4500", floor_area_sqft="850"),
        approved_source_contract=False,
    )

    assert result.fields["monthly_rent_sgd"].status == FieldStatus.AMBIGUOUS
    assert result.fields["floor_area_sqft"].status == FieldStatus.AMBIGUOUS
    assert {issue.code for issue in result.issues} == {
        "MONTHLY_RENT_SGD.AMBIGUOUS_UNIT",
        "FLOOR_AREA_SQFT.AMBIGUOUS_UNIT",
    }


def test_approved_source_contract_can_establish_sgd_monthly_meaning() -> None:
    result = normalize_fields(
        RawListingFields(monthly_rent_sgd="4500"),
        approved_source_contract=True,
    )
    rent = result.fields["monthly_rent_sgd"]
    assert rent.status == FieldStatus.PRESENT
    assert rent.value == Decimal(4500)


def test_invalid_values_have_stable_issue_codes() -> None:
    result = normalize_fields(
        RawListingFields(
            bedrooms=-1,
            availability_date="tomorrow",
            listing_url="relative/path",
        ),
        approved_source_contract=False,
    )

    assert result.fields["bedrooms"].status == FieldStatus.INVALID
    assert result.fields["availability_date"].status == FieldStatus.INVALID
    assert result.fields["listing_url"].status == FieldStatus.INVALID
    assert [issue.code for issue in result.issues] == [
        "BEDROOMS.OUT_OF_RANGE",
        "AVAILABILITY_DATE.INVALID_FORMAT",
        "LISTING_URL.INVALID_FORMAT",
    ]


def test_timestamp_fixture_is_timezone_stable() -> None:
    # Keeps the contract's deterministic timestamp context explicit in this suite.
    assert datetime(2026, 8, 23, tzinfo=UTC).utcoffset().total_seconds() == 0


def test_two_person_policy_requires_explicit_booleans_and_positive_monthly_rent() -> None:
    result = normalize_fields(
        RawListingFields(
            max_occupants=2,
            landlord_resident="false",
            two_occupants_allowed=0,
            two_occupant_rent_sgd=RawRent(amount=0, currency="SGD", period="month"),
            utilities_included=False,
        ),
        approved_source_contract=False,
    )
    assert result.fields["max_occupants"].status == FieldStatus.PRESENT
    assert result.fields["landlord_resident"].status == FieldStatus.INVALID
    assert result.fields["two_occupants_allowed"].status == FieldStatus.INVALID
    assert result.fields["two_occupant_rent_sgd"].status == FieldStatus.INVALID
    assert result.fields["utilities_included"].status == FieldStatus.PRESENT
    assert result.fields["utilities_included"].value is False

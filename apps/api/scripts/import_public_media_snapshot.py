"""Import a bounded public listing plus attributed media for local testing."""

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select

from api.persistence.models import (
    Listing,
    ListingObservation,
    ListingSource,
    Property,
    Unit,
)

CAPTURED_AT = datetime(2026, 9, 3, 7, 30, tzinfo=UTC)
TAP_PAGE = "https://www.theassemblyplace.com/properties/18-penhas/"
MEDIA = (
    {
        "listing_id": "tap-18-penhas-lite",
        "url": "https://www.theassemblyplace.com/app/uploads/2023/11/L3-C2.jpeg",
        "page": TAP_PAGE,
        "scope": "unit",
    },
    {
        "listing_id": "tap-18-penhas-luxe",
        "url": "https://www.theassemblyplace.com/app/uploads/2023/11/M2.jpeg",
        "page": TAP_PAGE,
        "scope": "unit",
    },
    {
        "listing_id": "tap-18-penhas-luxe",
        "url": "https://www.theassemblyplace.com/app/uploads/2023/11/M6.jpeg",
        "page": TAP_PAGE,
        "scope": "unit",
    },
    {
        "listing_id": "tap-18-penhas-lite",
        "url": "https://www.theassemblyplace.com/app/uploads/2023/11/L4-C1.jpeg",
        "page": TAP_PAGE,
        "scope": "unit",
    },
    {
        "listing_id": "25323249",
        "url": "https://www.peopleplacesplanet.com.sg/globalassets/asia/people-places-planets/images/2019-ppr.jpg?height=800&mode=max&quality=85&width=1200",
        "page": "https://www.peopleplacesplanet.com.sg/experience-plq/learn-about-paya-lebar/",
        "scope": "development",
    },
    {
        "listing_id": "500231616",
        "url": "https://libeskind.com/wp-content/uploads/dawn-high-res-c-keppel-bay-pte-ltd-2280x1520.jpg",
        "page": "https://libeskind.com/work/reflections-at-keppel-bay/",
        "scope": "development",
    },
)


def metadata() -> dict[str, object]:
    values = {
        "property_address": "18 Penhas Road, Lavender, Singapore 208182",
        "unit_text": "TAP Lite room",
        "monthly_rent_sgd": "1600",
        "bedrooms": 1,
        "bathrooms": None,
        "floor_area_sqft": None,
        "furnished_status": "furnished",
        "availability_date": "2026-09-07",
        "listing_url": TAP_PAGE,
        "title": "TAP Lite room at 18 Penhas",
        "description": "Fully furnished room; flexible one-month lease; six-minute walk to Lavender MRT.",
    }
    return {
        "rule_set_version": "public-media-snapshot-v1",
        "issues": [],
        "fields": {
            name: {
                "status": "PRESENT" if value is not None else "MISSING",
                "value": value,
                "source_fields": [name],
                "rule_id": f"tap.snapshot.{name}.v1",
                "issue_code": None,
            }
            for name, value in values.items()
        },
    }


def ensure_tap_listing(session) -> Listing:
    source = session.scalar(
        select(ListingSource).where(ListingSource.platform == "theassemblyplace.com")
    )
    if source is None:
        source = ListingSource(
            source_type="property_portal",
            platform="theassemblyplace.com",
            name="The Assembly Place public snapshot",
        )
        session.add(source)
        session.flush()
    listing = session.scalar(
        select(Listing).where(
            Listing.source_id == source.id,
            Listing.external_listing_id == "tap-18-penhas-lite",
        )
    )
    if listing is not None:
        return listing
    property_entity = Property(
        name="18 Penhas",
        property_type="apartment",
        address="18 Penhas Road, Lavender, Singapore 208182",
    )
    session.add(property_entity)
    session.flush()
    unit = Unit(property_id=property_entity.id, unit_number="TAP Lite room", bedrooms=1)
    session.add(unit)
    session.flush()
    listing = Listing(
        source_id=source.id,
        unit_id=unit.id,
        external_listing_id="tap-18-penhas-lite",
        source_url=TAP_PAGE,
        listing_type="room",
        listed_at=CAPTURED_AT,
        status="active",
        asking_rent=Decimal(1600),
        currency="SGD",
        available_from=date(2026, 9, 7),
    )
    session.add(listing)
    session.flush()
    session.add(
        ListingObservation(
            listing_id=listing.id,
            observed_at=CAPTURED_AT,
            asking_rent=Decimal(1600),
            currency="SGD",
            available_from=date(2026, 9, 7),
            status="active",
            bedrooms=1,
            furnishing="furnished",
            lease_term="1 month flexible",
            listing_url=TAP_PAGE,
            title="TAP Lite room at 18 Penhas",
            description="Fully furnished room; flexible one-month lease; six-minute walk to Lavender MRT. Public details subject to source verification.",
            normalization_rule_set_version="public-media-snapshot-v1",
            source_provenance="approved",
            normalization_metadata=metadata(),
        )
    )
    return listing


def ensure_tap_luxe_listing(session, lite: Listing) -> Listing:
    listing = session.scalar(
        select(Listing).where(
            Listing.source_id == lite.source_id,
            Listing.external_listing_id == "tap-18-penhas-luxe",
        )
    )
    if listing is not None:
        return listing
    unit = Unit(
        property_id=lite.unit.property_id,
        unit_number="TAP Luxe room",
        bedrooms=1,
        bathrooms=Decimal(1),
    )
    session.add(unit)
    session.flush()
    listing = Listing(
        source_id=lite.source_id,
        unit_id=unit.id,
        external_listing_id="tap-18-penhas-luxe",
        source_url=TAP_PAGE,
        listing_type="room",
        listed_at=CAPTURED_AT,
        status="active",
        asking_rent=Decimal(2500),
        currency="SGD",
        available_from=CAPTURED_AT.date(),
    )
    session.add(listing)
    session.flush()
    luxe_metadata = metadata()
    updates = {
        "monthly_rent_sgd": "2500",
        "bathrooms": "1",
        "availability_date": CAPTURED_AT.date().isoformat(),
        "title": "TAP Luxe room at 18 Penhas",
        "description": "Fully furnished room with ensuite bathroom; flexible one-month lease; six-minute walk to Lavender MRT.",
    }
    for field, value in updates.items():
        luxe_metadata["fields"][field]["value"] = value
        luxe_metadata["fields"][field]["status"] = "PRESENT"
    session.add(
        ListingObservation(
            listing_id=listing.id,
            observed_at=CAPTURED_AT,
            asking_rent=Decimal(2500),
            currency="SGD",
            available_from=CAPTURED_AT.date(),
            status="active",
            bedrooms=1,
            bathrooms=Decimal(1),
            furnishing="furnished",
            lease_term="1 month flexible",
            listing_url=TAP_PAGE,
            title="TAP Luxe room at 18 Penhas",
            description="Fully furnished room with ensuite bathroom; flexible one-month lease; six-minute walk to Lavender MRT. Public details subject to source verification.",
            normalization_rule_set_version="public-media-snapshot-v1",
            source_provenance="approved",
            normalization_metadata=luxe_metadata,
        )
    )
    return listing


def main() -> None:
    raise SystemExit("Legacy local media writer disabled by SPEC-035. Use the approved intake/storage path; existing files require the dry-run migration tool.")


if __name__ == "__main__":
    main()

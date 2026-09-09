"""Import a small, idempotent PropertyGuru snapshot for local product testing.

The records below were read from PropertyGuru's public rental results on 2026-09-03.
This is deliberately a bounded development snapshot, not a crawler. Re-running the
script appends no duplicate observations for the same capture timestamp.
"""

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
from api.persistence.session import SessionFactory

CAPTURED_AT = datetime(2026, 9, 3, 5, 0, tzinfo=UTC)
SOURCE_PAGE = "https://www.propertyguru.com.sg/property-for-rent"

LISTINGS = (
    {
        "id": "500252883",
        "title": "Cuscaden Reserve",
        "address": "8 Cuscaden Road, Tanglin / Holland / Bukit Timah",
        "rent": 6000,
        "beds": 1,
        "baths": 1,
        "area": 700,
        "available": date(2026, 9, 10),
        "type": "condominium",
    },
    {
        "id": "500242546",
        "title": "Equatorial Apartments",
        "address": "48 Meyer Road, East Coast / Marine Parade",
        "rent": 12000,
        "beds": 4,
        "baths": 4,
        "area": 2500,
        "available": None,
        "type": "apartment",
    },
    {
        "id": "500244529",
        "title": "Windy Heights",
        "address": "80 Jalan Daud, Eunos / Geylang / Paya Lebar",
        "rent": 10500,
        "beds": 5,
        "baths": 5,
        "area": 4975,
        "available": None,
        "type": "condominium",
    },
    {
        "id": "21937485",
        "title": "The Clift",
        "address": "21 McCallum Street, Boat Quay / Raffles Place / Marina",
        "rent": 4300,
        "beds": 1,
        "baths": 1,
        "area": 527,
        "available": date(2026, 12, 12),
        "type": "apartment",
    },
    {
        "id": "25323249",
        "title": "Park Place Residences",
        "address": "2 Paya Lebar Road, Eunos / Geylang / Paya Lebar",
        "rent": 4500,
        "beds": 2,
        "baths": 1,
        "area": 646,
        "available": date(2026, 10, 31),
        "type": "condominium",
    },
    {
        "id": "500234372",
        "title": "DUO Residences",
        "address": "1 Fraser Street, Beach Road / Bugis / Rochor",
        "rent": 4800,
        "beds": 1,
        "baths": 1,
        "area": 721,
        "available": date(2026, 10, 15),
        "type": "apartment",
    },
    {
        "id": "500231616",
        "title": "Reflections at Keppel Bay",
        "address": "1 Keppel Bay View, Harbourfront / Telok Blangah",
        "rent": 8500,
        "beds": 3,
        "baths": 2,
        "area": 1528,
        "available": None,
        "type": "condominium",
    },
    {
        "id": "500244784",
        "title": "Butterworth 8",
        "address": "4 Butterworth Lane, East Coast / Marine Parade",
        "rent": 5800,
        "beds": 3,
        "baths": 3,
        "area": 1313,
        "available": None,
        "type": "condominium",
    },
    {
        "id": "500212115",
        "title": "Parc Esta",
        "address": "900 Sims Avenue, Eunos / Geylang / Paya Lebar",
        "rent": 7000,
        "beds": 3,
        "baths": 2,
        "area": 1023,
        "available": None,
        "type": "condominium",
    },
    {
        "id": "500249657",
        "title": "374 Clementi Avenue 4",
        "address": "374 Clementi Avenue 4, Buona Vista / West Coast / Clementi New Town",
        "rent": 3100,
        "beds": 2,
        "baths": 1,
        "area": 732,
        "available": None,
        "type": "hdb_block",
    },
)


def listing_url(external_id: str, title: str) -> str:
    slug = title.lower().replace("@", "at").replace(" ", "-")
    if external_id == "500249657":
        return (
            f"https://www.propertyguru.com.sg/listing/hdb-for-rent-{slug}-{external_id}"
        )
    return f"https://www.propertyguru.com.sg/listing/for-rent-{slug}-{external_id}"


def metadata(item: dict[str, object]) -> dict[str, object]:
    values = {
        "property_address": item["address"],
        "unit_text": None,
        "monthly_rent_sgd": str(item["rent"]),
        "bedrooms": item["beds"],
        "bathrooms": str(item["baths"]),
        "floor_area_sqft": str(item["area"]),
        "furnished_status": None,
        "availability_date": item["available"].isoformat()
        if item["available"]
        else None,
        "listing_url": listing_url(str(item["id"]), str(item["title"])),
        "title": item["title"],
        "description": f"Development snapshot captured from {SOURCE_PAGE}",
    }
    fields = {}
    for name, value in values.items():
        fields[name] = {
            "status": "PRESENT" if value is not None else "MISSING",
            "value": value,
            "source_fields": [name],
            "rule_id": f"propertyguru.snapshot.{name}.v1",
            "issue_code": None,
        }
    return {
        "rule_set_version": "propertyguru-snapshot-v1",
        "fields": fields,
        "issues": [],
    }


def main() -> None:
    created = skipped = 0
    with SessionFactory.begin() as session:
        source = session.scalar(
            select(ListingSource).where(
                ListingSource.name == "PropertyGuru development snapshot"
            )
        )
        if source is None:
            source = ListingSource(
                source_type="property_portal",
                platform="propertyguru.com.sg",
                name="PropertyGuru development snapshot",
            )
            session.add(source)
            session.flush()
        for item in LISTINGS:
            listing = session.scalar(
                select(Listing).where(
                    Listing.source_id == source.id,
                    Listing.external_listing_id == item["id"],
                )
            )
            if listing is None:
                property_entity = Property(
                    name=str(item["title"]),
                    property_type=str(item["type"]),
                    address=str(item["address"]),
                )
                session.add(property_entity)
                session.flush()
                unit = Unit(
                    property_id=property_entity.id,
                    bedrooms=int(item["beds"]),
                    bathrooms=Decimal(str(item["baths"])),
                    area_sqft=Decimal(str(item["area"])),
                )
                session.add(unit)
                session.flush()
                listing = Listing(
                    source_id=source.id,
                    unit_id=unit.id,
                    external_listing_id=str(item["id"]),
                    source_url=listing_url(str(item["id"]), str(item["title"])),
                    listing_type="whole_unit",
                    listed_at=CAPTURED_AT,
                    status="active",
                    asking_rent=Decimal(str(item["rent"])),
                    currency="SGD",
                    available_from=item["available"],
                )
                session.add(listing)
                session.flush()
            exists = session.scalar(
                select(ListingObservation.id).where(
                    ListingObservation.listing_id == listing.id,
                    ListingObservation.observed_at == CAPTURED_AT,
                )
            )
            if exists:
                skipped += 1
                continue
            session.add(
                ListingObservation(
                    listing_id=listing.id,
                    observed_at=CAPTURED_AT,
                    asking_rent=Decimal(str(item["rent"])),
                    currency="SGD",
                    available_from=item["available"],
                    status="active",
                    bedrooms=int(item["beds"]),
                    bathrooms=Decimal(str(item["baths"])),
                    area_sqft=Decimal(str(item["area"])),
                    listing_url=listing.source_url,
                    title=str(item["title"]),
                    description=f"Public listing snapshot; verify availability at source. Captured from {SOURCE_PAGE}",
                    normalization_rule_set_version="propertyguru-snapshot-v1",
                    source_provenance="approved",
                    normalization_metadata=metadata(item),
                )
            )
            created += 1
    print({"created": created, "skipped": skipped, "source": SOURCE_PAGE})


if __name__ == "__main__":
    main()

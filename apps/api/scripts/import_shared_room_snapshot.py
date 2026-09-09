"""Import a bounded snapshot of public Singapore room-rental listings."""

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

CAPTURED_AT = datetime(2026, 9, 3, 5, 20, tzinfo=UTC)

ROOMS = (
    {
        "platform": "99.co",
        "id": "99-yishun-713",
        "title": "Common room at 713 Yishun Street 71",
        "address": "713 Yishun Street 71, Yishun",
        "rent": 550,
        "area": 250,
        "bath": None,
        "furnishing": "furnished",
        "mrt": "Yishun MRT · 11 min (870 m)",
        "available": None,
        "property_type": "hdb_block",
        "url": "https://www.99.co/singapore/rent?rental_type=room",
    },
    {
        "platform": "99.co",
        "id": "99-tampines-405",
        "title": "Common room at 405 Tampines Street 41",
        "address": "405 Tampines Street 41, Tampines",
        "rent": 900,
        "area": 171,
        "bath": None,
        "furnishing": "furnished",
        "mrt": "Tampines MRT · 7 min (501 m)",
        "available": date(2026, 9, 9),
        "property_type": "hdb_block",
        "url": "https://www.99.co/singapore/rent?rental_type=room",
    },
    {
        "platform": "99.co",
        "id": "99-woodlands-787b",
        "title": "Common room at 787B Woodlands Crescent",
        "address": "787B Woodlands Crescent, Woodlands",
        "rent": 900,
        "area": 110,
        "bath": None,
        "furnishing": "partially_furnished",
        "mrt": "Admiralty MRT · 6 min (431 m)",
        "available": None,
        "property_type": "hdb_block",
        "url": "https://www.99.co/singapore/rent?rental_type=room",
    },
    {
        "platform": "99.co",
        "id": "99-hougang-112",
        "title": "Master room at 112 Hougang Avenue 1",
        "address": "112 Hougang Avenue 1, Hougang",
        "rent": 1300,
        "area": 150,
        "bath": 1,
        "furnishing": "partially_furnished",
        "mrt": "Kovan MRT · 10 min (774 m)",
        "available": None,
        "property_type": "hdb_block",
        "url": "https://www.99.co/singapore/rent?rental_type=room",
    },
    {
        "platform": "99.co",
        "id": "99-summerdale",
        "title": "Common room at Summerdale",
        "address": "6 Boon Lay Drive, Jurong West",
        "rent": 1350,
        "area": 200,
        "bath": None,
        "furnishing": "furnished",
        "mrt": "Boon Lay MRT · 10 min (767 m)",
        "available": None,
        "property_type": "condominium",
        "url": "https://www.99.co/singapore/rent?rental_type=room",
    },
    {
        "platform": "99.co",
        "id": "99-bedok-183",
        "title": "Common room at 183 Bedok North Road",
        "address": "183 Bedok North Road, Bedok",
        "rent": 900,
        "area": 200,
        "bath": None,
        "furnishing": "unfurnished",
        "mrt": "Tanah Merah MRT · 7 min (524 m)",
        "available": None,
        "property_type": "hdb_block",
        "url": "https://www.99.co/singapore/rent?rental_type=room",
    },
    {
        "platform": "99.co",
        "id": "99-clementi-337",
        "title": "Common room at 337 Clementi Avenue 2",
        "address": "337 Clementi Avenue 2, Clementi",
        "rent": 1400,
        "area": 100,
        "bath": None,
        "furnishing": "furnished",
        "mrt": "Clementi MRT · 6 min (438 m)",
        "available": None,
        "property_type": "hdb_block",
        "url": "https://www.99.co/singapore/rent?rental_type=room",
    },
    {
        "platform": "99.co",
        "id": "99-aljunied-99",
        "title": "Common room at 99 Aljunied Crescent",
        "address": "99 Aljunied Crescent, Eunos / Geylang / Paya Lebar",
        "rent": 1300,
        "area": 150,
        "bath": None,
        "furnishing": "furnished",
        "mrt": "Aljunied MRT · 8 min (569 m)",
        "available": None,
        "property_type": "hdb_block",
        "url": "https://www.99.co/singapore/rooms/property/99-aljunied-crescent-hdb-hWDNv4Gd9ePibdfKebPPNr",
    },
    {
        "platform": "propertyguru.com.sg",
        "id": "25629718",
        "title": "Common room at Bayshore Park",
        "address": "60 Bayshore Road, Bedok / Upper East Coast",
        "rent": 1650,
        "area": 200,
        "bath": None,
        "furnishing": None,
        "mrt": "Source lists a shared-bath common room",
        "available": None,
        "property_type": "condominium",
        "url": "https://www.propertyguru.com.sg/listing/for-rent-bayshore-park-25629718",
    },
    {
        "platform": "propertyguru.com.sg",
        "id": "60065733",
        "title": "Common room at Penrose",
        "address": "20 Sims Drive, Eunos / Geylang / Paya Lebar",
        "rent": 1200,
        "area": 100,
        "bath": None,
        "furnishing": None,
        "mrt": "Common room with shared bath",
        "available": None,
        "property_type": "condominium",
        "url": "https://www.propertyguru.com.sg/listing/for-rent-penrose-60065733",
    },
)


def normalization_metadata(item: dict[str, object]) -> dict[str, object]:
    values = {
        "property_address": item["address"],
        "unit_text": "shared room",
        "monthly_rent_sgd": str(item["rent"]),
        "bedrooms": 1,
        "bathrooms": str(item["bath"]) if item["bath"] is not None else None,
        "floor_area_sqft": str(item["area"]),
        "furnished_status": item["furnishing"],
        "availability_date": item["available"].isoformat()
        if item["available"]
        else None,
        "listing_url": item["url"],
        "title": item["title"],
        "description": item["mrt"],
    }
    return {
        "rule_set_version": "shared-room-snapshot-v1",
        "issues": [],
        "fields": {
            name: {
                "status": "PRESENT" if value is not None else "MISSING",
                "value": value,
                "source_fields": [name],
                "rule_id": f"shared-room.snapshot.{name}.v1",
                "issue_code": None,
            }
            for name, value in values.items()
        },
    }


def main() -> None:
    created = skipped = 0
    with SessionFactory.begin() as session:
        sources = {}
        for platform in {str(item["platform"]) for item in ROOMS}:
            source = session.scalar(
                select(ListingSource).where(ListingSource.platform == platform)
            )
            if source is None:
                source = ListingSource(
                    source_type="property_portal",
                    platform=platform,
                    name=f"{platform} development snapshot",
                )
                session.add(source)
                session.flush()
            sources[platform] = source
        for item in ROOMS:
            source = sources[str(item["platform"])]
            listing = session.scalar(
                select(Listing).where(
                    Listing.source_id == source.id,
                    Listing.external_listing_id == item["id"],
                )
            )
            if listing is None:
                property_entity = Property(
                    name=str(item["title"]),
                    property_type=str(item["property_type"]),
                    address=str(item["address"]),
                )
                session.add(property_entity)
                session.flush()
                unit = Unit(
                    property_id=property_entity.id,
                    unit_number="shared room",
                    bedrooms=1,
                    bathrooms=Decimal(str(item["bath"]))
                    if item["bath"] is not None
                    else None,
                    area_sqft=Decimal(str(item["area"])),
                )
                session.add(unit)
                session.flush()
                listing = Listing(
                    source_id=source.id,
                    unit_id=unit.id,
                    external_listing_id=str(item["id"]),
                    source_url=str(item["url"]),
                    listing_type="room",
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
                    bedrooms=1,
                    bathrooms=Decimal(str(item["bath"]))
                    if item["bath"] is not None
                    else None,
                    area_sqft=Decimal(str(item["area"])),
                    unit_number="shared room",
                    furnishing=item["furnishing"],
                    listing_url=str(item["url"]),
                    title=str(item["title"]),
                    description=str(item["mrt"]),
                    normalization_rule_set_version="shared-room-snapshot-v1",
                    source_provenance="approved",
                    normalization_metadata=normalization_metadata(item),
                )
            )
            created += 1
    print({"created": created, "skipped": skipped})


if __name__ == "__main__":
    main()

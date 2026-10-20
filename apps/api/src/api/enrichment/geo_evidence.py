from datetime import UTC, datetime

from sqlalchemy import and_, or_, select

from api.persistence.models import Property, PropertyGeoFact


def precise_geo_predicate(now: datetime | None = None):
    """One source of truth for search, amenities and route-origin eligibility."""
    return and_(
        PropertyGeoFact.is_current.is_(True),
        PropertyGeoFact.ambiguous.is_(False),
        PropertyGeoFact.latitude.is_not(None),
        PropertyGeoFact.longitude.is_not(None),
        PropertyGeoFact.expires_at > (now or datetime.now(UTC)),
        select(Property.id)
        .where(
            Property.id == PropertyGeoFact.property_id,
            Property.address.is_not_distinct_from(PropertyGeoFact.standardized_address),
            or_(
                PropertyGeoFact.postal_code.is_(None),
                Property.postal_code == PropertyGeoFact.postal_code,
            ),
        )
        .exists(),
        or_(
            and_(
                PropertyGeoFact.provider == "onemap",
                PropertyGeoFact.provider_version == "common-elastic-v2",
                PropertyGeoFact.precision.in_(("postal", "building")),
            ),
            and_(
                PropertyGeoFact.provider == "manual",
                PropertyGeoFact.precision == "manual",
                PropertyGeoFact.manual_actor.is_not(None),
                PropertyGeoFact.manual_reason.is_not(None),
            ),
        ),
    )


def usable_geo_fact(
    fact: PropertyGeoFact | None,
    now: datetime | None = None,
    *,
    property_record: Property | None = None,
) -> bool:
    if (
        fact is None
        or not fact.is_current
        or fact.ambiguous
        or fact.latitude is None
        or fact.longitude is None
    ):
        return False
    if fact.expires_at <= (now or datetime.now(UTC)):
        return False
    if property_record is not None and (
        fact.standardized_address != property_record.address
        or (
            fact.postal_code is not None
            and fact.postal_code != property_record.postal_code
        )
    ):
        return False
    return (
        fact.provider == "onemap"
        and fact.provider_version == "common-elastic-v2"
        and fact.precision in {"postal", "building"}
    ) or (
        fact.provider == "manual"
        and fact.precision == "manual"
        and bool(fact.manual_actor)
        and bool(fact.manual_reason)
    )

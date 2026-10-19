from datetime import UTC, datetime

from sqlalchemy import and_, or_

from api.persistence.models import PropertyGeoFact


def precise_geo_predicate(now: datetime | None = None):
    """One source of truth for search, amenities and route-origin eligibility."""
    return and_(
        PropertyGeoFact.is_current.is_(True),
        PropertyGeoFact.ambiguous.is_(False),
        PropertyGeoFact.latitude.is_not(None),
        PropertyGeoFact.longitude.is_not(None),
        PropertyGeoFact.expires_at > (now or datetime.now(UTC)),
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


def usable_geo_fact(fact: PropertyGeoFact | None, now: datetime | None = None) -> bool:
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

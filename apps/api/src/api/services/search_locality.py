"""Retrieval scope, not a renter constraint or a claim of measured commute.

Inspect complete published input before paging. District/source links stay coarse;
only current precise property geo can support straight-line proximity.
"""

from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt

from sqlalchemy import select

from api.domain.campus_references import campus_search_terms
from api.domain.location_catalog import place_key, station_reference
from api.enrichment.geo_evidence import precise_geo_predicate
from api.persistence.models import Listing, ListingObservation, PropertyGeoFact, Unit


@dataclass(frozen=True)
class SearchLocality:
    anchor: str
    terms: tuple[str, ...]
    latitude: float | None = None
    longitude: float | None = None
    radius_m: int = 3000
    reference_address: str | None = None
    reference_disclosure: str | None = None

    def disclosure(self):
        ref = station_reference(self.anchor)
        return {
            "anchor": self.anchor,
            "reference_address": self.reference_address,
            "assumption": self.reference_disclosure or (ref.disclosure()
            if ref
            else "具体目的地参考；并非已核实通勤。"),
            "radius_m": self.radius_m,
            "radius_is_retrieval_default": True,
            "distance_kind": "straight_line_not_route",
            "coverage": "仅当前库存；区域线索不能证明距离，缺少坐标的广告可能遗漏。",
        }


def default_locality(request):
    anchors = request.locations or request.soft_locations or request.destination_anchors
    # Do not silently elect one destination as the user's primary among several.
    if len(anchors) != 1:
        return None
    anchor = anchors[0]
    ref = station_reference(anchor)
    terms = ref.area.search_terms if ref else campus_search_terms(anchor)
    return SearchLocality(anchor, terms) if terms else None


def candidate_location_texts(session, documents):
    ids = [d.observation_id for d in documents]
    rows = (
        session.scalars(
            select(ListingObservation).where(ListingObservation.id.in_(ids))
        ).all()
        if ids
        else []
    )
    evidence = {}
    for row in rows:
        metadata = row.normalization_metadata or {}
        source = metadata.get("source_details") or {}
        raw = metadata.get("source_evidence") or {}
        # Native address/MRT labels, not arbitrary descriptions mentioning places.
        evidence[row.id] = tuple(
            str(v)
            for v in (source.get("mrt"), raw.get("address"))
            if isinstance(v, str) and v.strip()
        )
    return {
        d.listing_id: (d.address or "", *evidence.get(d.observation_id, ()))
        for d in documents
    }


def precise_locations(session, documents):
    ids = [d.listing_id for d in documents]
    if not ids:
        return {}
    rows = session.execute(
        select(Listing.id, PropertyGeoFact.latitude, PropertyGeoFact.longitude)
        .join(Unit, Listing.unit_id == Unit.id)
        .join(PropertyGeoFact, PropertyGeoFact.property_id == Unit.property_id)
        .where(Listing.id.in_(ids), precise_geo_predicate())
    ).all()
    return {row[0]: (float(row[1]), float(row[2])) for row in rows}


def distance_m(a, b):
    lat1, lon1, lat2, lon2 = map(radians, (*a, *b))
    h = (
        sin((lat2 - lat1) / 2) ** 2
        + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    )
    return 6371008.8 * 2 * asin(sqrt(min(1, h)))


def text_matches(terms, texts):
    return any(place_key(term) in place_key(text) for term in terms for text in texts)


def locality_match(locality, texts, point):
    if (
        locality.latitude is not None
        and locality.longitude is not None
        and point is not None
    ):
        distance = distance_m((locality.latitude, locality.longitude), point)
        if distance <= locality.radius_m:
            return (
                "DESTINATION_PRECISE_NEARBY",
                f"当前精确坐标与参考点直线距离约{round(distance)}米；不是步行或通勤距离。",
            )
        # Precise evidence wins over a broad district label.
        return None
    if text_matches(locality.terms, texts):
        return (
            "DESTINATION_COARSE_HINT",
            "来源地址/MRT标签关联目标区域，尚未核实实际距离或通勤；不代表位于默认半径内。",
        )
    return None


def resolve_owned_locality(
    session, request, *, user_id, task_id, preference_revision, provider
):
    """Reuse tenant-owned observations; never put an assumed MRT in user needs."""
    from dataclasses import replace
    from datetime import UTC, datetime

    from api.enrichment.providers import AddressProviderError
    from api.services.commutes import CommuteService
    from api.services.location_references import (
        DestinationReferenceLookup,
        StationReferenceLookup,
    )

    locality = default_locality(request)
    if locality is None or not user_id or not task_id:
        return locality
    if locality.anchor not in request.destination_anchors:
        # Residential MRT reference: read-only provider evidence, not a private commute destination.
        try:
            result = StationReferenceLookup(provider).resolve(locality.anchor)
        except AddressProviderError:
            return locality
        if result.latitude is None:
            return locality
        return replace(
            locality,
            latitude=result.latitude,
            longitude=result.longitude,
            reference_address=result.standardized_address,
        )
    service = CommuteService(session)
    task = service._owned_task(user_id, task_id)
    service._require_revision(task, preference_revision)
    now = datetime.now(UTC)
    destination = next(
        (
            d
            for d in service.current_destinations(user_id=user_id, task_id=task_id)
            if d.raw_text == locality.anchor
            and d.expires_at > now
            and not d.ambiguous
            and d.latitude is not None
            and (
                d.confirmed_by_user
                or (
                    d.provider == "onemap" and d.provider_version == "common-elastic-v2"
                )
            )
        ),
        None,
    )
    if destination is None:
        try:
            destination = service.resolve_destination(
                user_id=user_id,
                task_id=task_id,
                kind="custom",
                raw_text=locality.anchor,
                preference_revision=preference_revision,
                provider=DestinationReferenceLookup(provider),
            )
            session.commit()  # observational only; user's staged need updates remain uncommitted
        except AddressProviderError:
            return (
                locality  # retain coarse source recall without pretending route success
            )
    if destination.ambiguous or destination.latitude is None:
        return locality
    return replace(
        locality,
        latitude=float(destination.latitude),
        longitude=float(destination.longitude),
        reference_address=destination.standardized_address,
        reference_disclosure=("采用用户已确认的具体端点，不以默认MRT替换。" if destination.confirmed_by_user else None),
    )

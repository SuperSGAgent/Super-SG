"""Retrieval scope, not a renter constraint or a claim of measured commute.

Inspect complete published input before paging. District/source links stay coarse;
only current precise property geo can support straight-line proximity.
"""

from dataclasses import dataclass

from sqlalchemy import select

from api.domain.campus_references import campus_search_terms
from api.domain.geo_math import distance_m
from api.domain.location_catalog import place_key, station_reference
from api.enrichment.geo_evidence import precise_geo_predicate
from api.persistence.models import Listing, PropertyGeoFact, Unit
from api.services.location_references import (
    destination_reference_disclosure,
    destination_reference_name,
)


@dataclass(frozen=True)
class SearchLocality:
    anchor: str
    terms: tuple[str, ...]
    latitude: float | None = None
    longitude: float | None = None
    radius_m: int = 3000
    reference_address: str | None = None
    reference_disclosure: str | None = None
    station_points: tuple[tuple[str, float, float], ...] = ()

    def disclosure(self):
        ref = station_reference(destination_reference_name(self.anchor))
        return {
            "anchor": self.anchor,
            "reference_address": self.reference_address,
            "assumption": self.reference_disclosure or destination_reference_disclosure(self.anchor) or (ref.disclosure()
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
    reference = destination_reference_name(anchor)
    ref = station_reference(reference)
    terms = ref.area.search_terms if ref else campus_search_terms(reference)
    if not terms and request.destination_anchors:
        # A department inherits coarse discovery context, never its parent's
        # actual route endpoint. This also works without warm station caches.
        from api.domain.campus_references import CAMPUS_REFERENCES
        from api.services.dynamic_places import contextual_child
        child = contextual_child(anchor)
        if child:
            parent = next((r for r in CAMPUS_REFERENCES if r["query"] == child[1]), None)
            terms = parent["terms"] if parent else ()
    return SearchLocality(anchor, terms) if terms else None


def candidate_location_texts(session, documents):
    bundles = session.info.get("evidence_projection_readview", {})
    if not all(d.listing_id in bundles for d in documents):
        from api.services.evidence_projection import load_bundles
        bundles = load_bundles(session, documents)
    result = {}
    from api.domain.reference_points import origin_reference_points
    for d in documents:
        bundle = bundles.get(d.listing_id, {})
        texts = list(bundle.get("location_texts", (d.address or "",)))
        points = bundle.get("origin_points")
        if points is None:
            points = [p.__dict__ for p in origin_reference_points(d.address,
                {"source_details": {"mrt": ";".join(texts)}}, title=d.title, description=d.description)]
        for point in points:
            ref = station_reference(point["query"])
            if ref:
                texts.append(ref.query)
        result[d.listing_id] = tuple(texts)
    return result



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
    if locality.latitude is not None and locality.longitude is not None:
        distances = [distance_m((locality.latitude, locality.longitude), (lat, lon))
                     for query, lat, lon in locality.station_points if place_key(query) in {place_key(t) for t in texts}]
        if distances:
            closest = min(distances)
            if closest <= locality.radius_m * 2:
                return ("DESTINATION_REFERENCE_NEARBY" if closest <= locality.radius_m else "DESTINATION_REFERENCE_REACHABLE",
                    f"广告所述公共参考站点与目的地参考点直线距离约{round(closest)}米；仅用于探索排序，不是房源坐标、接驳或公共交通时间。")
    if text_matches(locality.terms, texts):
        return (
            "DESTINATION_COARSE_HINT",
            "来源地址/MRT标签关联目标区域，尚未核实实际距离或通勤；不代表位于默认半径内。",
        )
    return None


def owned_station_points(session, user_id, provider):
    import hashlib
    import re
    from datetime import UTC, datetime

    from sqlalchemy import inspect

    from api.enrichment.domain import AddressResolution
    from api.enrichment.providers import OneMapAddressProvider
    from api.persistence.models import OwnedProviderResult
    from api.services.location_references import StationReferenceLookup
    if not isinstance(provider, OneMapAddressProvider) or not inspect(session.connection()).has_table("owned_provider_results"):
        return ()
    namespace = "address:onemap-common-elastic-v2:" + hashlib.sha256(provider.token.encode()).hexdigest()
    rows = session.scalars(select(OwnedProviderResult).where(OwnedProviderResult.owner_user_id==user_id,
        OwnedProviderResult.kind==namespace, OwnedProviderResult.expires_at>datetime.now(UTC),
        OwnedProviderResult.payload.is_not(None)))
    points = {}
    for row in rows:
        try:
            result = AddressResolution.model_validate(row.payload)
        except ValueError:
            continue
        if not StationReferenceLookup._trusted(result):
            continue
        for candidate in result.candidates:
            name = re.sub(r"\([^)]*\)", "", candidate.building or "").strip()
            ref = station_reference(name)
            if ref and place_key(candidate.address)==place_key(result.standardized_address or ""):
                points[ref.query] = (ref.query, result.latitude, result.longitude)
    return tuple(sorted(points.values()))


def resolve_owned_locality(
    session, request, *, user_id, task_id, preference_revision, provider
):
    """Reuse tenant-owned observations; never put an assumed MRT in user needs."""
    from dataclasses import replace
    from datetime import UTC, datetime

    from api.enrichment.providers import AddressProviderError
    from api.services.commutes import CommuteService
    from api.services.dynamic_places import DestinationPlaceLookup, OwnedPlaceLookup
    from api.services.location_references import (
        StationReferenceLookup,
    )

    locality = default_locality(request)
    if not user_id or not task_id:
        return locality
    if locality is None:
        if len(request.destination_anchors) != 1:
            return None
        locality = SearchLocality(request.destination_anchors[0], ())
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
            lookup = OwnedPlaceLookup(session, user_id=user_id, task_id=task_id,
                provider=DestinationPlaceLookup(provider))
            destination = service.resolve_destination(
                user_id=user_id,
                task_id=task_id,
                kind="custom",
                raw_text=locality.anchor,
                preference_revision=preference_revision,
                provider=lookup,
            )
            if lookup.reference_expires_at is not None:
                destination.expires_at = min(destination.expires_at, lookup.reference_expires_at)
            session.commit()  # observational only; user's staged need updates remain uncommitted
        except AddressProviderError:
            return (
                locality  # retain coarse source recall without pretending route success
            )
    if destination.ambiguous or destination.latitude is None:
        return locality
    from api.services.rental_destination_address import (
        owned_address_reference_disclosure,
    )
    address_disclosure = owned_address_reference_disclosure(session, user_id=user_id, task_id=task_id,
        query=locality.anchor, address=destination.standardized_address)
    return replace(
        locality,
        latitude=float(destination.latitude),
        longitude=float(destination.longitude),
        reference_address=destination.standardized_address,
        station_points=owned_station_points(session, user_id, provider),
        reference_disclosure=("采用用户已确认的具体端点，不以默认MRT替换。" if destination.confirmed_by_user else address_disclosure),
    )

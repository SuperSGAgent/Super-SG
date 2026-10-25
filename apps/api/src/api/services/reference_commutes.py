"""Task-fenced reference measurements without pretending a station is a home.

Workflow tool results persist this observation. No fake PropertyGeoFact or precise
CommuteRouteCache row is created; existing provider budgets still apply.
"""

from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy.orm import Session

from api.commute.comparison import compare_itineraries
from api.commute.domain import Coordinate, RouteQuery
from api.commute.estimates import (
    CommuteEstimateRequest,
    estimate_scenario,
    scenario_disclosure,
)
from api.commute.providers import OneMapRouteProvider, RouteProvider, RouteProviderError
from api.config import settings
from api.domain.campus_references import campus_disclosure, default_campus
from api.domain.preferences import PreferenceState
from api.domain.reference_points import ReferencePoint, origin_reference_points
from api.enrichment.providers import (
    AddressProvider,
    AddressProviderError,
    OneMapAddressProvider,
)
from api.persistence.models import ListingObservation, ListingSearchDocument
from api.services.commutes import CommuteService, PreferenceRevisionStaleError
from api.services.evidence_projection import load_bundles
from api.services.location_references import (
    DestinationReferenceLookup,
    StationReferenceLookup,
)
from api.services.route_budget import BudgetedRouteProvider
from api.services.search import _projection_metadata


def _fence(
    session: Session,
    *,
    user_id: str,
    task_id: UUID,
    revision: int,
    listing_id: UUID,
    observation_id: UUID,
    catalog: str,
) -> ListingSearchDocument:
    service = CommuteService(session)
    task = service._owned_task(user_id, task_id)
    service._require_revision(task, revision)
    if task.status != "active" or task.task_type != "find_home":
        raise ValueError("ROUTE.ACTIVE_TASK_REQUIRED")
    doc = session.get(ListingSearchDocument, listing_id, populate_existing=True)
    if (
        doc is None
        or doc.publication_status != "published"
        or doc.lifecycle_status != "active"
        or doc.observation_id != observation_id
        or _projection_metadata(session).catalog_revision != catalog
    ):
        raise PreferenceRevisionStaleError("reference source changed")
    return doc


def reference_candidate_commute(
    session: Session,
    *,
    user_id: str,
    task_id: UUID,
    preference_revision: int,
    listing_id: UUID,
    anchor: str,
    state: PreferenceState,
    address_provider: AddressProvider,
    route_provider: RouteProvider | None = None,
    qualified_pool: dict[str, dict[str, Any]] | None = None,
    catalog_fence: str | None = None,
) -> dict[str, Any]:
    started = monotonic()
    doc = session.get(ListingSearchDocument, listing_id, populate_existing=True)
    if doc is None:
        raise ValueError("ROUTE.LISTING_NOT_CURRENT")
    if qualified_pool is None:
        from api.services.rental_search import search_request_for_preferences
        from api.services.search import search_listings

        qualified_pool = {
            str(r.listing_id): {"observation_id": str(r.observation_id)}
            for r in search_listings(
                session,
                search_request_for_preferences(state, infer_legacy_evidence=False),
            ).listings
        }
    if str(listing_id) not in qualified_pool or str(
        qualified_pool[str(listing_id)]["observation_id"]
    ) != str(doc.observation_id):
        raise ValueError("ROUTE.LISTING_OUTSIDE_QUALIFIED_POOL")
    catalog = catalog_fence or _projection_metadata(session).catalog_revision
    observation_id = doc.observation_id
    _fence(
        session,
        user_id=user_id,
        task_id=task_id,
        revision=preference_revision,
        listing_id=listing_id,
        observation_id=observation_id,
        catalog=catalog,
    )
    bundle = load_bundles(session, [doc]).get(doc.listing_id, {})
    cached_points = bundle.get("origin_points")
    if cached_points is None:
        observation = session.get(ListingObservation, observation_id)
        points = origin_reference_points(doc.address, observation.normalization_metadata or {},
            title=doc.title, description=doc.description)
    else:
        points = tuple(ReferencePoint(**p) for p in cached_points)
    if not points:
        return {
            "status": "needs_origin",
            "destination": anchor,
            "message": "这套房缺少可定位的楼栋/邮编，也没有可用的广告标注站点；这条线路暂不能估算，仍可比较其他条件。",
        }
    now = datetime.now(UTC)
    request = CommuteEstimateRequest(
        task_id=task_id,
        preference_revision=preference_revision,
        feedback_revision=state.consultation.listing_feedback.revision,
        client_request_id=uuid5(
            NAMESPACE_URL,
            f"reference-route:{task_id}:{observation_id}:{anchor}:{preference_revision}",
        ),
    )
    scenario = estimate_scenario(state, request, task_id, now=now)
    if scenario is None:
        return {
            "status": "unsupported",
            "message": "当前方式或时段不受支持；不会悄悄更换出行要求。",
        }
    if not settings.route_provider_ready and route_provider is None:
        return {
            "status": "unavailable",
            "message": "路线服务未配置，当前无法查询参考行程；不代表没有房源。",
        }
    if isinstance(address_provider, OneMapAddressProvider):
        address_provider = OneMapAddressProvider(
            token=address_provider.token, timeout_seconds=0.8
        )
    from api.services.provider_cache import CachedAddressProvider
    if isinstance(address_provider, OneMapAddressProvider):
        address_provider = CachedAddressProvider(address_provider, bind=session.get_bind(), user_id=user_id)
    lookup = DestinationReferenceLookup(address_provider, max_candidate_attempts=1)
    from api.services.conversation_commutes import DestinationLookup

    try:
        point, origin, origin_attempts = resolve_origin_reference(points, lookup)
        from api.services.dynamic_places import OwnedPlaceLookup
        destination = OwnedPlaceLookup(session, user_id=user_id, task_id=task_id,
            provider=DestinationLookup(lookup)).resolve(anchor)
    except AddressProviderError as exc:
        return {
            "status": "unavailable",
            "reason": exc.code,
            "message": "本次参考点查询失败，不代表没有适合房源；现有条件保留。",
        }
    if not StationReferenceLookup._trusted(
        origin
    ) or not StationReferenceLookup._trusted(destination):
        return {
            "status": "needs_reference",
            "message": "现有标注还不能对应可查询的公共参考点，暂不编造时间；可继续比较其他房源条件。",
            "origin_reference": point.label,
            "destination": anchor,
            "unresolved_endpoints": [name for name, result in (("origin", origin), ("destination", destination))
                                     if not StationReferenceLookup._trusted(result)],
            "origin_attempts": origin_attempts,
        }
    # No task/property lock is held across network I/O. Check every source again afterwards.
    session.rollback()
    _fence(
        session,
        user_id=user_id,
        task_id=task_id,
        revision=preference_revision,
        listing_id=listing_id,
        observation_id=observation_id,
        catalog=catalog,
    )
    query = RouteQuery(
        origin=Coordinate(latitude=origin.latitude, longitude=origin.longitude),
        destination=Coordinate(
            latitude=destination.latitude, longitude=destination.longitude
        ),
        mode=scenario.mode,
        time_semantics=scenario.time_semantics,
        travel_at=scenario.travel_at,
        max_walk_distance_m=scenario.max_walk_distance_m,
        max_transfers=scenario.max_transfers,
    )
    provider = route_provider or BudgetedRouteProvider(
        OneMapRouteProvider(settings.ONEMAP_ROUTE_TOKEN, timeout_seconds=2.5),
        bind=session.get_bind(),
        user_id=user_id,
        task_id=task_id,
        cache_enabled=True,
    )
    from api.commute.reference_choice import (
        MeasuredReference,
        choose_measured_reference,
    )

    measured, attempts = [], []
    last_route_error = None
    physical_calls = 0
    remaining_points = [p for p in points if p != point]
    options = [point] + (remaining_points[:1] if point.basis != "advertised_address" else [])
    for index, candidate in enumerate(options):
        if index and monotonic() - started > 4.5:
            break  # leave room for one bounded address and route call
        if index:
            try:
                candidate, candidate_origin, extra = resolve_origin_reference((candidate,), lookup, max_attempts=1)
                origin_attempts.extend(extra)
            except AddressProviderError as exc:
                attempts.append({"label": candidate.label, "status": "unavailable", "reason": exc.code})
                continue
            if not StationReferenceLookup._trusted(candidate_origin):
                attempts.append({"label": candidate.label, "status": "unresolved"})
                continue
        else:
            candidate_origin = origin
        _fence(session, user_id=user_id, task_id=task_id, revision=preference_revision,
               listing_id=listing_id, observation_id=observation_id, catalog=catalog)
        candidate_query = query.model_copy(update={"origin": Coordinate(
            latitude=candidate_origin.latitude, longitude=candidate_origin.longitude)})
        calls_before = getattr(provider, "provider_calls", 0)
        try:
            observed = provider.calculate(candidate_query)
        except RouteProviderError as exc:
            last_route_error = exc
            attempts.append({"label": candidate.label, "status": "unavailable", "reason": exc.code})
            continue
        finally:
            physical_calls += getattr(provider, "provider_calls", calls_before + 1) - calls_before
            _fence(session, user_id=user_id, task_id=task_id, revision=preference_revision,
                   listing_id=listing_id, observation_id=observation_id, catalog=catalog)
        if observed.status == "available" and observed.itineraries:
            measured.append(MeasuredReference(candidate, candidate_origin, observed,
                bool(getattr(provider, "last_cache_hit", False))))
            attempts.append({"label": candidate.label, "status": "measured"})
        else:
            attempts.append({"label": candidate.label, "status": "unavailable"})
    if not measured:
        if last_route_error is not None:
            raise last_route_error
        return {"status": "unavailable", "origin_attempts": origin_attempts,
                "origin_comparison": {"attempts": attempts},
                "message": "本次未查到参考路线，不代表该区域没有适合房源。"}
    selected = choose_measured_reference(measured)
    point, origin, result = selected.point, selected.origin, selected.result
    first = result.itineraries[0]
    return {
        "status": "succeeded",
        "verified_route": False,
        "measured_reference_route": True,
        "measurement_scope": "reference_endpoints_not_property_doorstep",
        "origin_reference": {
            "label": point.label,
            "basis": point.basis,
            "source_field": point.source_field,
            "query": point.query,
            "address": origin.standardized_address,
        },
        "destination_reference": {
            "label": anchor,
            "address": destination.standardized_address,
        },
        "origin_comparison": {
            "selection_policy": "lowest_mean_among_measured_references_not_global_or_doorstep",
            "selected_label": point.label, "attempts": attempts,
            "source_reference_count": len(points), "measured_reference_count": len(measured),
            "advertised_access_minutes": point.advertised_access_minutes,
            "source_quote": point.source_quote,
        },
        "origin_measurements": [{"label": m.point.label, "source_field": m.point.source_field,
            "source_quote": m.point.source_quote, "origin": m.origin.model_dump(mode="json"),
            "result": m.result.model_dump(mode="json")} for m in measured],
        "other_origin_references_not_compared": [p.label for p in points if p.label not in {a["label"] for a in attempts}],
        "missing_access_legs": [
            "房源门口到参考起点未核实",
            "参考终点到实际公司/学校门口未核实",
        ],
        "assumptions": scenario_disclosure(state, scenario),
        "destination_assumption": (campus_disclosure(anchor) if default_campus(anchor) else None),
        "route": {
            "status": "available",
            "comparison": compare_itineraries([i.model_dump(mode="json") for i in result.itineraries]),
            "total_minutes": first.total_seconds / 60,
            "expires_at": (result.queried_at + timedelta(minutes=15)).isoformat(),
            "travel_at": query.travel_at.isoformat(),
            "mode": query.mode.value,
            "itineraries": [r.model_dump(mode="json") for r in result.itineraries],
            "provider": result.provider,
            "provider_version": result.provider_version,
        },
        "binding": {
            "task_id": str(task_id),
            "listing_id": str(listing_id),
            "observation_id": str(observation_id),
            "preference_revision": preference_revision,
            "catalog_revision": catalog,
        },
        "provider_calls": physical_calls,
        "provider_cache_hit": selected.cache_hit,
        "instruction": "可以解释真实参考线路、换乘、工具总分钟数；必须明确这是参考点之间行程，未知接驳未计入。不能说已核实房源门到门通勤或因此宣称全部条件满足。",
    }


def resolve_origin_reference(points, lookup, *, max_attempts=2):
    """Try at most two source-linked alternatives, never invent a closest stop.

    A malformed first advertised address must not hide an explicit station in
    another native/source field. Each result remains bound to its exact span.
    """
    import re

    attempts = []
    last_error = None
    last = None
    for point in points[:min(2, max(1, max_attempts))]:
        postal = re.fullmatch(
            r"\s*(?:(?:邮编|postal(?:\s+code)?|singapore)\s*[:：]?\s*)?(\d{6})\s*",
            point.query, re.IGNORECASE,
        )
        query = postal.group(1) if postal else point.query
        if point.basis == "advertised_station":
            from api.domain.location_catalog import station_reference
            station = station_reference(point.label)
            if station:
                query = station.query
        try:
            result = lookup.resolve(query)
        except AddressProviderError as exc:
            attempts.append({"query": query, "source_field": point.source_field, "status": exc.code})
            last_error = exc
            continue
        attempts.append({"query": query, "source_field": point.source_field,
                         "status": "resolved" if StationReferenceLookup._trusted(result) else "unresolved"})
        last = (point, result)
        if StationReferenceLookup._trusted(result):
            return point, result, attempts
    if last:
        return *last, attempts
    raise last_error

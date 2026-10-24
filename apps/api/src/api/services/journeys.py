"""Owned, bounded point-to-point travel independent of housing inventory."""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from api.commute.comparison import compare_itineraries
from api.commute.domain import Coordinate, RouteQuery
from api.commute.estimates import reference_departure
from api.commute.providers import OneMapRouteProvider, RouteProvider
from api.config import settings
from api.domain.campus_references import campus_disclosure, default_campus
from api.domain.journeys import JourneyState
from api.domain.location_catalog import place_key, station_reference
from api.enrichment.providers import (
    AddressProvider,
    AddressProviderError,
    OneMapAddressProvider,
)
from api.services.commutes import CommuteService
from api.services.conversation_commutes import DestinationLookup
from api.services.location_references import (
    DestinationReferenceLookup,
    StationReferenceLookup,
)
from api.services.route_budget import BudgetedRouteProvider


def _fence(session: Session, user_id: str, task_id: UUID, revision: int):
    service = CommuteService(session)
    task = service._owned_task(user_id, task_id)
    service._require_revision(task, revision)
    if task.status != "active" or task.task_type != "find_home":
        raise ValueError("ROUTE.ACTIVE_TASK_REQUIRED")


def resolve_journey_endpoint(provider: AddressProvider, query: str):
    """Canonical query result is separate from the literal trip input.

    A same-name unique building candidate can be resolved by its full address;
    never choose among different buildings/campuses on the user's behalf.
    """
    lookup = DestinationReferenceLookup(provider, max_candidate_attempts=1)
    # A Chinese possessive connector between Latin address components is not
    # part of a street/building name. Keep the complete user report unchanged;
    # normalize only this search separator, never drop address identifiers.
    lookup_query = re.sub(r"(?<=[A-Za-z0-9])\s*的\s*(?=[A-Za-z0-9])", " ", query)
    result = DestinationLookup(lookup).resolve(lookup_query)
    if lookup_query != query:
        result = result.model_copy(update={"query_text": query})
    if lookup._trusted(result) or station_reference(query) is not None:
        return result
    # A postcode may identify several platforms of the SAME registered MRT
    # complex. Offer its explicit public reference instead of inventing a unique
    # postal/property point or asking the user to choose a future platform.
    if re.fullmatch(r"\d{6}", query) and result.candidates:
        names = {
            re.sub(r"\([^)]*\)", "", c.building or "").strip()
            for c in result.candidates
        }
        refs = [station_reference(name) for name in names]
        if all(refs) and len({ref.query for ref in refs}) == 1:
            ref = refs[0]
            resolved = lookup.resolve(ref.query)
            if lookup._trusted(resolved):
                return resolved
    if len(result.candidates) == 1:
        c = result.candidates[0]
        keys = {
            place_key(c.building or ""),
            place_key(c.address),
            place_key(f"{c.block or ''} {c.road or ''}"),
        }
        if c.building and c.block and c.road:
            # User-provided building + street can precede/follow one another.
            # Match complete normalized spans, never a building substring that
            # could discard a conflicting block, road or postal identifier.
            street = f"{c.block} {c.road}"
            for address in (f"{c.building} {street}", f"{street} {c.building}"):
                keys.add(place_key(address))
                if c.postal_code:
                    keys.add(place_key(f"{address} {c.postal_code}"))
                    keys.add(place_key(f"{address} SINGAPORE {c.postal_code}"))
        if place_key(lookup_query) in keys - {"", "nil"}:
            precise = provider.resolve(c.address)
            if lookup._trusted(precise) and place_key(
                precise.standardized_address or ""
            ) == place_key(c.address):
                return precise.model_copy(update={"query_text": query})
    return result


def resolve_endpoint_pair(origin_provider, destination_provider, origin_query, destination_query):
    """Only provider I/O runs concurrently; callers never pass SQL sessions.

    Independent wrappers keep diagnostic counters local. Executor settlement is
    bounded by the existing provider timeouts, including an error on either side.
    """
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="journey-endpoints") as pool:
        origin = pool.submit(resolve_journey_endpoint, origin_provider, origin_query)
        destination = pool.submit(resolve_journey_endpoint, destination_provider, destination_query)
        return origin.result(), destination.result()


def plan_journey(
    session: Session,
    *,
    user_id: str,
    task_id: UUID,
    preference_revision: int,
    journey: JourneyState,
    address_provider: AddressProvider,
    route_provider: RouteProvider | None = None,
    state_fence=None,
) -> dict:
    check_fence = state_fence or _fence
    check_fence(session, user_id, task_id, preference_revision)
    base = {
        "journey_input": journey.model_dump(mode="json"),
        "authority": "temporary_user_reported_trip_not_rental_requirements",
    }
    if journey.origin is None or journey.destination is None:
        return base | {
            "status": "needs_endpoint",
            "missing": "origin" if journey.origin is None else "destination",
            "message": "只需在聊天中补充缺少的起点或终点；不要求先创建房源或填写租房条件。",
        }
    if journey.mode not in {"transit", "walk"} or journey.time_semantics != "depart_at":
        return base | {
            "status": "unsupported",
            "message": "暂不支持该方式或到达时间查询，不会悄悄改成公共交通或倒推出发。",
        }
    now = datetime.now(UTC)
    departure = journey.travel_at or reference_departure(now)
    if departure <= now or departure > now + timedelta(days=30):
        return base | {
            "status": "unsupported",
            "message": "出发日期超出当前可查询窗口，请确认日期；不替换成另一个日期。",
        }
    if route_provider is None and not settings.route_provider_ready:
        return base | {
            "status": "unavailable",
            "message": "路线服务暂未配置，不能声称查到了线路或分钟数。",
        }
    if isinstance(address_provider, OneMapAddressProvider):
        address_provider = OneMapAddressProvider(
            token=address_provider.token, timeout_seconds=0.8
        )
    from api.services.provider_cache import CachedAddressProvider
    if isinstance(address_provider, OneMapAddressProvider):
        address_provider = CachedAddressProvider(address_provider, bind=session.get_bind(), user_id=user_id)
    # Release the read transaction before bounded external lookups.
    session.rollback()
    try:
        if isinstance(address_provider, CachedAddressProvider):
            # Cache wrappers own separate short-lived sessions/counters; the
            # conversation transaction is already released above.
            destination_provider = CachedAddressProvider(address_provider.provider,
                bind=session.get_bind(), user_id=user_id)
            origin, destination = resolve_endpoint_pair(address_provider, destination_provider,
                journey.origin.query, journey.destination.query)
        else:
            origin = resolve_journey_endpoint(address_provider, journey.origin.query)
            destination = resolve_journey_endpoint(address_provider, journey.destination.query)
    except AddressProviderError as exc:
        return base | {
            "status": "unavailable",
            "code": exc.code,
            "message": "本次地点服务失败，出行上下文保留；不要编造线路或要求重填租房需求。",
        }
    check_fence(session, user_id, task_id, preference_revision)
    endpoints = {}
    for name, raw, resolved in (
        ("origin", journey.origin, origin),
        ("destination", journey.destination, destination),
    ):
        ref = station_reference(raw.query) or (
            station_reference(resolved.query_text)
            if resolved.query_text != raw.query
            else None
        )
        endpoints[name] = {
            "reported_query": raw.query,
            "evidence_quote": raw.evidence_quote,
            "reference_disclosure": campus_disclosure(raw.query) if default_campus(raw.query) else (
                f"该邮编涉及同一地铁站的多个站体，使用{ref.query}作为公共参考点，不声称邮编唯一对应这个入口。"
                if ref
                and station_reference(raw.query) is None
                and resolved.query_text != raw.query
                else ref.disclosure()
                if ref
                else None
            ),
            "resolved_address": resolved.standardized_address,
            "precision": resolved.precision,
            "candidates": [c.model_dump(mode="json") for c in resolved.candidates]
            if not StationReferenceLookup._trusted(resolved)
            else [],
        }
        if not StationReferenceLookup._trusted(resolved):
            return base | {
                "status": "needs_resolution",
                "missing": name,
                "endpoints": endpoints,
                "message": "该端点未能唯一定位。保留另一端点，只在影响判断时自然澄清；不能把地点候选当作路线成功。",
            }
    session.rollback()
    check_fence(session, user_id, task_id, preference_revision)
    query = RouteQuery(
        origin=Coordinate(latitude=origin.latitude, longitude=origin.longitude),
        destination=Coordinate(
            latitude=destination.latitude, longitude=destination.longitude
        ),
        mode=journey.mode,
        time_semantics=journey.time_semantics,
        travel_at=departure,
    )
    provider = route_provider or BudgetedRouteProvider(
        OneMapRouteProvider(settings.ONEMAP_ROUTE_TOKEN, timeout_seconds=2.5),
        bind=session.get_bind(),
        user_id=user_id,
        task_id=task_id,
        cache_enabled=True,
    )
    calls_before = getattr(provider,"provider_calls",0)
    result = provider.calculate(query)
    physical_calls = getattr(provider,"provider_calls",calls_before+1) - calls_before
    check_fence(session, user_id, task_id, preference_revision)
    if result.status != "available" or not result.itineraries:
        return base | {
            "status": "unavailable",
            "endpoints": endpoints,
            "message": "本次没有返回可用行程；不是地址丢失，也不代表没有房源。",
        }
    return base | {
        "status": "succeeded",
        "provider_calls": physical_calls,
        "provider_cache_hit": getattr(provider,"last_cache_hit",False),
        "verified_route": False,
        "measured_reference_route": True,
        "measurement_scope": "reference_endpoints_not_property_doorstep",
        "endpoints": endpoints,
        "assumptions": (
            "按用户给出的出发时刻查询。"
            if journey.travel_at
            else "未指定时段，采用下个工作日08:30（新加坡时间）作为参考。"
        )
        + "这是地图参考点之间行程，不是实时保证或房源门到门硬条件确认。",
        "route": {
            "status": "available",
            "comparison": compare_itineraries([i.model_dump(mode="json") for i in result.itineraries]),
            "total_minutes": result.itineraries[0].total_seconds / 60,
            "itineraries": [i.model_dump(mode="json") for i in result.itineraries],
            "travel_at": departure.isoformat(),
            "mode": journey.mode,
            "expires_at": (result.queried_at + timedelta(minutes=15)).isoformat(),
            "provider": result.provider,
            "provider_version": result.provider_version,
        },
        "binding": {
            "task_id": str(task_id),
            "preference_revision": preference_revision,
        },
        "instruction": "用真实行程解释如何搭乘；分钟数绑定travel_references，线路/换乘说明绑定itinerary_references。只改临时出行上下文，不改租房筛选；不要让用户自行到其他地图重复输入。",
    }

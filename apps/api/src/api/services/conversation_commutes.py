"""One-candidate route observation using existing ownership, geo and budget services.

No preference writes or asynchronous promises. A route belongs to the observed
pre-commit revision; the final conversational turn can advance its linear fence.
It is immutable historical evidence in that turn, not a future-current cache claim.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid5

from api.commute.domain import CommuteBatchRequest
from api.commute.estimates import (
    DESTINATION_FIELDS,
    CommuteEstimateRequest,
    estimate_scenario,
    scenario_disclosure,
)
from api.commute.providers import OneMapRouteProvider, RouteProviderError
from api.config import settings
from api.domain.location_catalog import station_reference
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState
from api.persistence.models import CommuteRouteCache
from api.services.commutes import CommuteService
from api.services.conversation_route_evidence import POLICY
from api.services.location_references import (
    REFERENCE_POLICY,
    DestinationReferenceLookup,
)
from api.services.route_budget import BudgetedRouteProvider


class DestinationLookup:
    """Resolve exact endpoints without discarding conflicting address evidence.

    A postal search is useful for compound addresses. Only a unique trusted
    postal result with an exactly agreeing address/building may be accepted;
    arbitrary remaining prose or a different street keeps the endpoint unresolved.
    """

    def __init__(self, provider):
        self.provider = provider

    def resolve(self, raw_text):
        codes = set(re.findall(r"(?<![0-9])[0-9]{6}(?![0-9])", raw_text))
        query = next(iter(codes)) if len(codes) == 1 else raw_text
        result = self.provider.resolve(query)
        if len(codes) > 1:
            return result.model_copy(update={"query_text": raw_text, "standardized_address": None,
                "postal_code": None, "latitude": None, "longitude": None,
                "precision": "unresolved", "ambiguous": bool(result.candidates)})
        if query != raw_text:
            remainder = re.sub(r"(?<![0-9])[0-9]{6}(?![0-9])", " ", raw_text)
            remainder = re.sub(
                r"\b(?:singapore|postal(?:\s+code)?)\b|邮编|新加坡",
                " ", remainder, flags=re.IGNORECASE,
            )
            def normalize(text):
                return " ".join(re.sub(r"[^\w]+", " ", text.casefold()).split())
            expected = normalize(remainder)
            candidate = result.candidates[0] if len(result.candidates) == 1 else None
            identities = (
                {
                    normalize(candidate.address),
                    normalize(f"{candidate.block or ''} {candidate.road or ''}"),
                    normalize(candidate.building or ""),
                }
                if candidate else set()
            )
            if (
                expected
                and expected in identities - {"", "nil"}
                and candidate is not None
                and candidate.postal_code == query
                and result.postal_code == query
                and result.precision == "postal"
                and not result.ambiguous
                and result.latitude is not None
                and result.provider == "onemap"
                and result.provider_version == "common-elastic-v2"
            ):
                return result.model_copy(update={"query_text": raw_text})
            return result.model_copy(
                update={
                    "query_text": raw_text,
                    "standardized_address": None,
                    "postal_code": None,
                    "latitude": None,
                    "longitude": None,
                    "precision": "unresolved",
                    "ambiguous": bool(result.candidates),
                }
            )
        return result


def check_candidate_commute(
    session,
    *,
    user_id,
    task_id,
    preference_revision,
    listing_id,
    destination_text=None,
    address_provider,
    route_provider=None,
    validated_state=None,
    qualified_pool=None,
    catalog_fence=None,
    deferred_reference_steps=None,
):
    service = CommuteService(session)
    task = service._owned_task(user_id, task_id)
    service._require_revision(task, preference_revision)
    if task.status != "active" or task.task_type != "find_home":
        raise ValueError("ROUTE.ACTIVE_TASK_REQUIRED")
    state = validated_state or PreferenceState.model_validate(
        task.preference_state or {}
    )
    from api.commute.capabilities import route_capabilities
    capability = route_capabilities(state)
    if not capability["requested_scenario_supported"]:
        return {"status": "unsupported", "reason": capability["unsupported_reason"],
                "route_capabilities": capability,
                "message": "当前路线接口不支持所要求的到达时刻/方式/时段；原要求保留，不会替换成默认出发查询。这不代表没有房源。"}
    anchors = tuple(
        dict.fromkeys(
            str(v.value) for v in state.values if v.field in DESTINATION_FIELDS
        )
    )
    if any(c.field in DESTINATION_FIELDS for c in state.pending_clarifications):
        return {
            "status": "needs_destination",
            "message": "常去地点仍有歧义，请先确认具体目的地。",
        }
    if not anchors:
        return {
            "status": "needs_destination",
            "message": "还没有已保存的常去地点，请说明要比较哪个目的地。",
        }
    if destination_text and destination_text not in anchors:
        raise ValueError("ROUTE.DESTINATION_NOT_IN_SAVED_NEEDS")
    if len(anchors) > 1 and not destination_text:
        return {
            "status": "needs_primary_destination",
            "destination_options": anchors,
            "message": "有多个常去地点，请确认先比较哪个；其他地点不算已匹配。",
        }
    anchor = destination_text or anchors[0]
    # Exact-property evidence remains strict; source references are a separate
    # measurement, never a fabricated property coordinate/cache foreign key.
    if service._origin(listing_id) is None:
        from api.services.reference_commutes import reference_candidate_commute
        return reference_candidate_commute(session, user_id=user_id, task_id=task_id,
            preference_revision=preference_revision, listing_id=listing_id,
            anchor=anchor, state=state, address_provider=address_provider,
            route_provider=route_provider, qualified_pool=qualified_pool,
            catalog_fence=catalog_fence, deferred_steps=deferred_reference_steps)
    request = CommuteEstimateRequest(
        task_id=task_id,
        preference_revision=preference_revision,
        feedback_revision=state.consultation.listing_feedback.revision,
        client_request_id=uuid5(
            NAMESPACE_URL,
            f"conversation-route:{user_id}:{task_id}:{preference_revision}:{listing_id}:{anchor}",
        ),
    )
    now = datetime.now(UTC)
    if estimate_scenario(state, request, task_id, now=now) is None:
        return {
            "status": "unsupported",
            "message": "当前指定方式/时段不受支持，不会改用另一种方式或倒推到达时间。",
        }
    if not settings.route_provider_ready and route_provider is None:
        return {
            "status": "unavailable",
            "message": "路线服务未配置好，仍可比较房源，但不能提供经过查询的分钟数。",
        }
    destination = next(
        (
            d
            for d in service.current_destinations(user_id=user_id, task_id=task_id)
            if d.raw_text == anchor
            and d.expires_at > now
            and (d.latitude is not None or d.candidates)
        ),
        None,
    )
    # A previously unresolved compound postal address may now be resolvable.
    # Keep old observations in history; do not let their cached ambiguity force
    # the renter back into the retired selection panel indefinitely.
    retry_compound = (
        destination is not None
        and destination.ambiguous
        and len(set(re.findall(r"(?<![0-9])[0-9]{6}(?![0-9])", anchor))) == 1
    )
    from api.services.location_references import (
        destination_reference_disclosure,
        destination_reference_name,
    )
    reference = station_reference(destination_reference_name(anchor))
    from api.domain.campus_references import default_campus
    retry_station = destination is not None and destination.ambiguous and (reference is not None or default_campus(destination_reference_name(anchor)))
    if destination is None or retry_compound or retry_station:
        destination = service.resolve_destination(
            user_id=user_id,
            task_id=task_id,
            kind=destination.kind if destination is not None else "custom",
            raw_text=anchor,
            preference_revision=preference_revision,
            provider=DestinationLookup(DestinationReferenceLookup(address_provider)),
        )
    if (
        destination.ambiguous
        or destination.latitude is None
        or (
            not destination.confirmed_by_user
            and destination.provider_version != "common-elastic-v2"
        )
    ):
        # Return evidence to the adviser, not a second UI workflow. A model
        # cannot silently select one campus from an address search result.
        payload = {
            "status": "needs_confirmation"
            if destination.candidates
            else "needs_resolution",
            "message": (
                "地点候选尚不能唯一对应用户所述终点。仅在影响比较时在聊天中自然澄清具体建筑或校区；不要求填写表单或点击地点选项，仍可继续其他找房工作。"
                if destination.candidates
                else "地点服务未返回地址候选，暂不能确定终点；这不代表用户没有提供地址。"
            ),
            "destination": {
                "id": str(destination.id),
                "raw_text": destination.raw_text,
                "standardized_address": destination.standardized_address,
                "candidates": list(destination.candidates or []),
            },
        }
        session.commit()  # Observational destination only; no task/preference edits.
        return payload
    # Destination observations are independent of preference commits. Release
    # its write fence before the route provider performs network I/O.
    session.commit()
    scenario = estimate_scenario(state, request, destination.id, now=now)
    query = CommuteBatchRequest(
        task_id=str(task_id),
        destination_id=str(destination.id),
        listing_ids=(str(listing_id),),
        preference_revision=preference_revision,
        mode=scenario.mode,
        time_semantics=scenario.time_semantics,
        travel_at=scenario.travel_at,
        max_walk_distance_m=scenario.max_walk_distance_m,
        max_transfers=scenario.max_transfers,
        max_provider_calls=1,
    )
    provider = route_provider or BudgetedRouteProvider(
        OneMapRouteProvider(settings.ONEMAP_ROUTE_TOKEN, timeout_seconds=3.0),
        bind=session.get_bind(),
        user_id=user_id,
        task_id=task_id,
    )
    try:
        result = service.calculate_batch(
            user_id=user_id,
            request=query,
            provider=provider,
            qualified_pool=qualified_pool,
            catalog_fence=catalog_fence,
        )
    except RouteProviderError:
        session.commit()  # Circuit/provider operational evidence only; no fake route.
        raise
    from api.services.rental_destination_address import (
        owned_address_reference_disclosure,
    )
    reference_disclosure = ("采用用户已确认的具体端点，不以默认MRT替换。"
        if destination.confirmed_by_user else owned_address_reference_disclosure(session,
            user_id=user_id, task_id=task_id, query=anchor, address=destination.standardized_address)
            or destination_reference_disclosure(anchor))
    for row in result["results"]:
        if row.get("cache_id") and row.get("status") == "available":
            cache = session.get(CommuteRouteCache, row["cache_id"])
            bindings = dict(cache.evidence.get("conversation_bound_states") or {})
            identity = state_identity(state)
            if identity not in bindings and len(bindings) >= 8:
                raise ValueError("ROUTE.OBSERVATION_BINDING_LIMIT")
            bindings[identity] = {
                "policy": POLICY,
                "source_revision": preference_revision,
            }
            cache.evidence = dict(cache.evidence) | {
                "conversation_bound_states": bindings,
                "destination_reference": {
                    "policy": REFERENCE_POLICY,
                    "assumed": bool((default_campus(destination_reference_name(anchor)) or (reference and reference.assumed)) and not destination.confirmed_by_user),
                    "address": destination.standardized_address,
                    "disclosure": reference_disclosure,
                },
            }
    session.commit()  # Durable provider/cache evidence, independent of final prose.
    rows = result.get("results", [])
    route = rows[0] if rows else None
    if route and route.get("cache_id"):
        from api.commute.comparison import attach_comparison, cache_itineraries
        cache = session.get(CommuteRouteCache, route["cache_id"])
        route = attach_comparison({**route, "itineraries": cache_itineraries(cache)})
    return {
        "status": "succeeded",
        "verified_route": bool(
            route
            and route.get("status") == "available"
            and not route.get("stale")
            and route.get("total_minutes") is not None
            and datetime.fromisoformat(route["expires_at"]) > datetime.now(UTC)
        ),
        "route": route,
        "assumptions": scenario_disclosure(state, scenario),
        "destination_reference": {
            "policy": REFERENCE_POLICY,
            "assumed": bool((default_campus(destination_reference_name(anchor)) or (reference and reference.assumed)) and not destination.confirmed_by_user),
            "address": destination.standardized_address,
            "disclosure": reference_disclosure,
        },
        "provider_calls": result.get("provider_calls", 0),
        "binding": {
            "task_id": str(task_id),
            "preference_revision": preference_revision,
            "listing_id": str(listing_id),
            "destination_text": anchor,
        },
        "scope": "observed pre-commit context only; not owner availability or a future-current route binding",
    }

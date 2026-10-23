"""Re-bind an immutable route observation only when every semantic/geo fence matches.

The existing route API/cache still uses exact preference revisions. This adviser
snapshot policy additionally proves unchanged typed needs across its final no-op
turn revision; it never relaxes calculation, ownership or concurrent-turn fences.
"""

from datetime import UTC, datetime
from uuid import UUID

from api.commute.estimates import DESTINATION_FIELDS
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState
from api.persistence.models import CommuteRouteCache
from api.services.commutes import CommuteError, CommuteService
from api.services.search import _projection_metadata

POLICY = "conversation-route-observation-v1"


def bound_route_records(
    session, *, user_id, task_id, state, refs, pending_base_revision=None
):
    if not refs:
        return {}
    service = CommuteService(session)
    task = service._owned_task(user_id, task_id)
    persisted = PreferenceState.model_validate(task.preference_state or {})
    if (
        task.status != "active"
        or task.task_type != "find_home"
        or (
            state_identity(state) != state_identity(persisted)
            and pending_base_revision != task.preference_revision
        )
    ):
        return {}
    identity = state_identity(state)
    now = datetime.now(UTC)
    anchors = {str(v.value) for v in state.values if v.field in DESTINATION_FIELDS}
    catalog = _projection_metadata(session).catalog_revision
    found = {}
    for listing_id, cache_id in refs.items():
        key = UUID(str(listing_id))
        cache = session.get(CommuteRouteCache, UUID(str(cache_id)))
        if (
            cache is None
            or cache.user_id != user_id
            or cache.task_id != task_id
            or cache.listing_id != key
            or cache.status != "available"
            or cache.stale
            or cache.expires_at <= now
            or cache.total_seconds is None
            or cache.evidence.get("context_version") != "advisor-route-v1"
            or cache.evidence.get("conversation_bound_states", {}).get(identity)
            != {"policy": POLICY, "source_revision": cache.preference_revision}
            or cache.evidence.get("catalog_revision") != catalog
        ):
            continue
        origin = service._origin(key)
        if origin is None or origin.id != cache.origin_geo_fact_id:
            continue
        try:
            destination = service.require_route_destination(
                user_id=user_id,
                task_id=task_id,
                destination_id=cache.destination_id,
                preference_revision=task.preference_revision,
            )
        except CommuteError:
            continue
        if destination.raw_text not in anchors:
            continue
        found[key] = cache
    return found

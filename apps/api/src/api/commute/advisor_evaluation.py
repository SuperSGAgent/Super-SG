"""Already caller-fenced route observations enter the single rental producer."""
from datetime import UTC, datetime

from api.commute.comparison import cache_itineraries, compare_itineraries
from api.domain.advisor_ranking import rank_search_result
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceField as F
from api.domain.rental_decision import (
    ValidatedRouteEvidence,
    assess_candidate,
    assessment_input,
    assessment_is_current,
    decision_evidence,
)
from api.domain.search import SearchScreening


def apply_route_evidence(state, result, routes, *, estimated=False):
    """Compatibility route adapter; existing callers own DB/scenario admission.

    Only an actual supplied route object, never source ScreeningEvidence or a
    private-route string, can create this typed derived observation. The sole
    producer performs its current condition comparison and ranking consumes it.
    """
    preference = next((value for value in state.values if value.field == F.COMMUTE_MAX_MINUTES), None)
    listings = []
    catalog = result.projection.catalog_revision if result.projection else "unavailable"
    for listing in result.listings:
        route = routes.get(listing.listing_id)
        if (route is None or preference is None or route.status not in {"available", "unavailable"}
                or route.status == "available" and route.total_seconds is None
                or getattr(route, "stale", False)
                or getattr(route, "listing_id", listing.listing_id) != listing.listing_id):
            listings.append(listing)
            continue
        now = datetime.now(UTC)
        if getattr(route, "expires_at", None) is not None and route.expires_at <= now:
            listings.append(listing)
            continue
        decision = getattr(listing, "candidate_assessment", None)
        if not assessment_is_current(decision, listing, state):
            decision = decision_evidence(listing, state, catalog_revision=catalog)
        context = decision.assessment_context
        # Real route-cache callers already fenced the task/query. Bind their
        # exact stored subject when the generic search read had no subject.
        if (context.owner_id is None and context.task_id is None
                and getattr(route, "user_id", None) is not None
                and getattr(route, "task_id", None) is not None
                and getattr(route, "expires_at", None) is not None):
            context = context.model_copy(update={"owner_id": str(route.user_id), "task_id": str(route.task_id)})
        if getattr(route, "preference_revision", state.revision) != state.revision:
            listings.append(listing)
            continue
        if ((context.owner_id is not None and getattr(route, "user_id", context.owner_id) != context.owner_id)
                or (context.task_id is not None and str(getattr(route, "task_id", context.task_id)) != context.task_id)):
            listings.append(listing)
            continue
        comparison = compare_itineraries(cache_itineraries(route)) if estimated else None
        minutes = comparison["median_minutes"] if comparison else None
        duration = minutes * 60 if minutes is not None else route.total_seconds
        reference_only = bool((getattr(route, "evidence", None) or {}).get("destination_reference", {}).get("assumed"))
        from api.domain.rental_decision import _identity
        scenario_fields = ("cache_key", "mode", "time_semantics", "travel_at", "timezone", "destination_id", "origin_geo_fact_id", "max_walk_distance_m", "max_transfers")
        scenario = {key: getattr(route, key, None) for key in scenario_fields}
        scenario_identity = _identity(scenario) if all(v is not None for v in scenario.values()) else None
        evidence = ValidatedRouteEvidence(route_id=str(route.id), listing_id=str(listing.listing_id),
            observation_id=str(listing.observation_id), preference_identity=state_identity(state),
            owner_id=context.owner_id, task_id=context.task_id, catalog_revision=context.catalog_revision,
            scenario_identity_sha256=scenario_identity, total_seconds=duration, status=route.status,
            basis="assumed_reference" if reference_only else "estimate" if estimated else "explicit",
            option_count=comparison["option_count"] if comparison else 1,
            statistic="median" if comparison and comparison["option_count"] > 1 else "observed_duration",
            observed_at=now, expires_at=getattr(route, "expires_at", None))
        raw = assessment_input(listing).model_copy(update={"validated_route_evidence": evidence})
        decision = assess_candidate(raw, context)
        listings.append(listing.model_copy(update={
            "validated_route_evidence": evidence,
            "screening": SearchScreening(**decision.screening_result.model_dump()),
            "candidate_assessment": decision,
            "missing_fields": tuple(field for field in listing.missing_fields
                if reference_only or (estimated and preference.strength.value == "hard")
                or field not in {"commute", F.COMMUTE_MAX_MINUTES.value})}))
    return rank_search_result(state, result.model_copy(update={"listings": tuple(listings)}))

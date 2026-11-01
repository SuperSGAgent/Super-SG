"""Per-final-candidate route ledger, never inferred from global batch success."""
from api.domain.preference_identity import state_identity


def detail_slot_comparison(call, step, tools, *, tools_remaining, seconds_remaining,
                           tokens_remaining, remaining_calls, control_allows_work):
    """One optional detail may yield to a real route check, never extra quota."""
    from api.domain.conversation_agent import CompareCommutes, ReadHome
    if (not isinstance(call, ReadHome) or tools_remaining != 1
            or not control_allows_work or seconds_remaining < 20 or tokens_remaining <= 6000):
        return None
    return next((c for c in remaining_calls if isinstance(c, CompareCommutes)), None) or selected_comparison_call(step, tools)


def selected_comparison_call(answer, tools):
    """Prepare an observed comparison pool, not a first-choice confirmation loop."""
    from api.commute.capabilities import route_capabilities
    from api.domain.conversation_agent import CompareCommutes
    from api.domain.rental_dialogue import rental_dialogue_policy
    from api.domain.rental_route_work import route_work_policy
    if not route_work_policy(tools).work_allowed:
        return None
    if answer.intent == "ask":
        return None
    if getattr(tools, 'search_is_partial', False):
        return None  # Inspecting old source restrictions is not discovery consent.
    if (not answer.listing_ids and answer.intent != "preview"
            and not rental_dialogue_policy(tools.state).automatic_comparison_ready):
        # Explicit observed selections/tools remain possible without a budget.
        # Only suppress unsolicited expansion of an unbounded search result.
        return None
    if not tools.allow_commute or not tools.search_request or len(tools.search_request.destination_anchors) != 1:
        return None
    if not route_capabilities(tools.state)["requested_scenario_supported"]:
        return None
    if tools.search_result is None or tools.search_identity != state_identity(tools.state):
        return None
    locality = getattr(tools, 'search_locality', None)
    if hasattr(tools, 'search_locality') and (locality is None or not locality.reference_address):
        return None  # Repair one shared endpoint before paying for candidate work.
    from api.services.candidate_pool import comparison_ids
    pending = comparison_ids(answer, tools)
    return CompareCommutes(tool="commute.compare", listing_ids=pending) if pending else None


def selected_commute_coverage(answer, tools):
    identity = state_identity(tools.state)
    selected = {str(i): "unchecked" for i in answer.listing_ids}
    for observation in tools.observations.values():
        if observation.get("preference_identity") != identity:
            continue
        listing = observation.get("listing", {}).get("listing_id")
        if listing not in selected:
            continue
        if observation.get("verified_route"):
            selected[listing] = "measured_property_route"
        elif observation.get("measured_reference_route"):
            selected[listing] = "measured_reference_route"
        elif selected[listing] == "unchecked" and observation.get("tool") == "commute.check":
            # A search/detail read is NOT a route attempt.
            selected[listing] = "unavailable:" + str(observation.get("reason") or observation.get("status") or "unknown")
    return selected

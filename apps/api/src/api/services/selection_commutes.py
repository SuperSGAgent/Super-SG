"""Per-final-candidate route ledger, never inferred from global batch success."""
from api.domain.preference_identity import state_identity


def selected_comparison_call(answer, tools):
    """A model-selected shortlist authorizes only its bounded read-side closure.

    No inferred candidates/conditions, no new provider budget, no retry of failed
    checks. The controller decides only whether the chosen IDs still need data.
    """
    from api.commute.capabilities import route_capabilities
    from api.domain.conversation_agent import CompareCommutes
    if not tools.allow_commute or not tools.search_request or len(tools.search_request.destination_anchors) != 1:
        return None
    if not route_capabilities(tools.state)["requested_scenario_supported"]:
        return None
    if tools.search_result is None or tools.search_identity != state_identity(tools.state):
        return None
    available = {r.listing_id for r in tools.search_result.listings}
    if not set(answer.listing_ids) <= available & tools.observed_listing_ids:
        return None  # ordinary answer validation rejects stale/unobserved IDs
    statuses = selected_commute_coverage(answer, tools)
    pending = tuple(i for i in answer.listing_ids[:3] if statuses[str(i)] == "unchecked")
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


def disclose_unchecked_selection(answer, tools):
    if not tools.allow_commute or not tools.search_request or not tools.search_request.destination_anchors:
        return answer
    statuses = selected_commute_coverage(answer, tools)
    unchecked = [str(i + 1) for i, listing in enumerate(answer.listing_ids) if statuses[str(listing)] == "unchecked"]
    if not unchecked:
        return answer
    # Deterministic evidence disclosure, not a new semantic decision or a claim
    # that unmeasured leads are unsuitable. Existing exact spans remain intact.
    chinese = any('\u3400' <= c <= '\u9fff' for c in tools.message)
    disclosure = ("候选" + "、".join(unchecked) + "的通勤本轮尚未计算，不代表不合适。" if chinese else
                  "Commutes for options " + ", ".join(unchecked) + " were not measured this turn; this does not make them unsuitable.")
    return answer.model_copy(update={"reply": answer.reply + "\n" + disclosure})

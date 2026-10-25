"""Compact model read view; persisted observations and validation keep full evidence."""
from copy import deepcopy
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from api.commute.display import duration_display_hints


def listing_view(row):
    keys = {"listing_id", "observation_id", "title", "address", "monthly_rent_sgd",
            "source_url", "offer_price_basis", "criterion_evidence", "max_occupants",
            "two_occupants_allowed", "two_occupant_rent_sgd", "locality_evidence"}
    out = {k: deepcopy(v) for k, v in row.items() if k in keys}
    if row.get("source_excerpt"):
        out["source_excerpt"] = row["source_excerpt"][:650]
        out["excerpt_is_partial"] = True
    # Remove only exact duplicated text, not unique offer restrictions.
    basis = out.get("offer_price_basis")
    excerpt = out.get("source_excerpt", "")
    if isinstance(basis, dict):
        text = basis.get("text")
        if isinstance(text, str) and text and text in excerpt:
            start = excerpt.index(text)
            basis.pop("text")
            basis["source_excerpt_span"] = [start, start + len(text)]
    return out


def route_freshness_view(route, now):
    """Display one absolute instant locally; raw observations remain authoritative.

    Model input must not compare a Singapore date with yesterday's UTC date.
    This read-time status does not renew the original measurement expiry.
    """
    raw = route.get("expires_at")
    try:
        expiry = datetime.fromisoformat(raw)
        if expiry.tzinfo is None:
            raise ValueError("expiry must be timezone-aware")
    except (ValueError, TypeError):
        route["freshness_at_read"] = "unavailable"
        return
    route["expires_at"] = expiry.astimezone(ZoneInfo("Asia/Singapore")).isoformat()
    route["freshness_at_read"] = "current" if expiry > now else "expired"
    route["remaining_validity_seconds"] = max(0, int((expiry - now).total_seconds()))


def model_tool_view(payload, *, now=None):
    out = deepcopy(payload)
    now = now or datetime.now(UTC)
    if "listings" in out:
        out["listings"] = [listing_view(r) for r in out["listings"]]
        out["listing_authority"] = "advertisement_not_current_availability; read detail for full restrictions"
        instructions = {r.get("offer_price_basis", {}).get("instruction") for r in out["listings"]
                        if isinstance(r.get("offer_price_basis"), dict)} - {None}
        if len(instructions) == 1:
            out["offer_price_instruction"] = next(iter(instructions))
            for row in out["listings"]:
                if isinstance(row.get("offer_price_basis"), dict):
                    row["offer_price_basis"].pop("instruction", None)
    for child in ([out] if "route" in out else []) + out.get("route_observations", []):
        route_freshness_view(child.get("route", {}), now)
        if child.get("route", {}).get("itineraries"):
            child["route"]["display_hints"] = duration_display_hints(child["route"])
        listing = child.get("listing", {})
        # Full cards already occur in the search list or batch top-level list.
        child["listing"] = {k: listing[k] for k in ("listing_id", "observation_id", "title", "address") if k in listing}
        child.pop("binding", None)
        child.pop("instruction", None)
        # Full alternative graphs persist for audits; model keeps selected route
        # plus comparison coverage/remaining origins, not repeated unbound paths.
        child.pop("origin_measurements", None)
        for itinerary in child.get("route", {}).get("itineraries", []):
            itinerary.pop("total_distance_meters", None)
            for leg in itinerary.get("legs", []):
                for key in ("start_time", "end_time", "agency_name", "distance_meters"):
                    leg.pop(key, None)
    return out


def model_observations_view(observations, *, selected_ids=None):
    """Review gets the same bounded model view, not duplicate raw route graphs."""
    out = {source: model_tool_view(value) for source, value in observations.items()}
    selected = {str(i) for i in selected_ids} if selected_ids is not None else None
    for value in out.values():
        # Only a guarded, already-frozen final selection may narrow review cards.
        # Full observations still drive validation; normal planning keeps paging.
        if selected and "listings" in value:
            rows = value["listings"]
            value["listings"] = [r for r in rows if str(r.get("listing_id")) in selected]
            value["review_scope"] = {"selection_frozen": True, "unselected_cards_omitted": len(rows) - len(value["listings"])}
        if selected and "candidate_index" in value:
            value["candidate_index"] = [r for r in value["candidate_index"] if str(r.get("listing_id")) in selected]
        if "route_observations" in value:
            value["route_observations"] = [
                {key: row[key] for key in ("source_id", "status", "listing", "reference_minutes", "reference_goal_comparison", "hard_doorstep_compliance") if key in row}
                for row in value["route_observations"]
            ]  # authoritative per-child source remains separately available
    return out

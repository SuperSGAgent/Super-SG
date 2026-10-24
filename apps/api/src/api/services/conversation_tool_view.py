"""Compact model read view; persisted observations and validation keep full evidence."""
from copy import deepcopy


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


def model_tool_view(payload):
    out = deepcopy(payload)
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
        listing = child.get("listing", {})
        # Full cards already occur in the search list or batch top-level list.
        child["listing"] = {k: listing[k] for k in ("listing_id", "observation_id", "title", "address") if k in listing}
        child.pop("binding", None)
        child.pop("instruction", None)
        child.pop("other_origin_references_not_compared", None)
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
        if "route_observations" in value:
            value["route_observations"] = [
                {key: row[key] for key in ("source_id", "status", "listing", "reference_minutes", "reference_goal_comparison", "hard_doorstep_compliance") if key in row}
                for row in value["route_observations"]
            ]  # authoritative per-child source remains separately available
    return out

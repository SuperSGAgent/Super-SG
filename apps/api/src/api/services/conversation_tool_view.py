"""Compact model read view; persisted observations and validation keep full evidence."""
from copy import deepcopy


def listing_view(row):
    keys = {"listing_id", "observation_id", "title", "address", "monthly_rent_sgd",
            "source_url", "offer_price_basis", "criterion_evidence", "max_occupants",
            "two_occupants_allowed", "two_occupant_rent_sgd", "locality_evidence"}
    out = {k: v for k, v in row.items() if k in keys}
    if row.get("source_excerpt"):
        out["source_excerpt"] = row["source_excerpt"][:650]
        out["excerpt_is_partial"] = True
    out["authority"] = "advertisement_not_current_availability; read detail for full restrictions"
    return out


def model_tool_view(payload):
    out = deepcopy(payload)
    if "listings" in out:
        out["listings"] = [listing_view(r) for r in out["listings"]]
    for child in out.get("route_observations", []):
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

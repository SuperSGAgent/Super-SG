"""Compact model read view; persisted observations and validation keep full evidence."""
from copy import deepcopy
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from api.commute.display import duration_display_hints


def listing_view(row):
    keys = {"listing_id", "observation_id", "title", "address", "monthly_rent_sgd",
            "source_url", "offer_price_basis", "criterion_evidence", "max_occupants", "landlord_resident",
            "two_occupants_allowed", "two_occupant_rent_sgd", "locality_evidence", "room_quality",
            "private_bathroom", "rental_decision"}
    out = {k: deepcopy(v) for k, v in row.items() if k in keys}
    if isinstance(out.get("room_quality"), dict):
        # Policy lives once in the prompt, not once per repeated detail card.
        out["room_quality"].pop("instruction", None)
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
    decision = out.get("rental_decision")
    if isinstance(decision, dict):
        # Parent IDs and global authority are already present; repeat neither
        # in every decision nor once again for each normalized amount.
        decision.pop("listing_id", None)
        decision.pop("observation_id", None)
        decision.pop("unknown_is_not_match", None)
        for amount in decision.get("advertised_fields", []):
            amount.pop("authority", None)
        if isinstance(basis, dict) and decision.get("offers"):
            basis.pop("source_offers", None)  # same quote/party/period, retained with offer IDs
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


def model_tool_view(payload, *, now=None, detail_limit=True):
    out = deepcopy(payload)
    now = now or datetime.now(UTC)
    if detail_limit and isinstance(out.get("candidate_index"), list) and len(out.get("listings", [])) > 3:
        # The complete metadata index remains discoverable. Detail cards have
        # their own continuation, not an invisible truncation to the old page.
        rows = out["listings"]
        offset = out.get("model_page_offset", 0)
        out["listings"] = rows[:3]
        out["next_offset"] = offset + 3
        out["detail_read_coverage"] = {
            "shown": 3, "raw_page_count": len(rows), "next_offset": offset + 3,
            "instruction": "All other indexed IDs remain available. Read detail for any useful ID or use next_offset for more detail cards before comparing its offer; omitted detail is not a rejected candidate.",
        }
    if isinstance(out.get("candidate_index"), list):
        # Same discovery facts/IDs and ordering, without repeating column names
        # and observation UUIDs. Raw observations retain full provenance fences.
        columns = ("listing_id", "title", "address", "scope", "advertised_monthly_field", "hard_failures")
        out["candidate_index"] = {
            "columns": list(columns),
            "rows": [[row.get(key) for key in columns] for row in out["candidate_index"]],
        }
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
    if "exploration_candidates" in out:
        shortlist = [listing_view(r) for r in out["exploration_candidates"]]
        shown = {r.get("listing_id") for r in out.get("listings", [])}
        out["exploration_candidate_ids"] = [r.get("listing_id") for r in shortlist]
        out["exploration_candidates"] = [r for r in shortlist if r.get("listing_id") not in shown]
        # One policy per tool result, not one paragraph per repeated card.
        cards = [*out.get("listings", []), *out["exploration_candidates"]]
        instructions = {r.get("offer_price_basis", {}).get("instruction") for r in cards
                        if isinstance(r.get("offer_price_basis"), dict)} - {None}
        if len(instructions) == 1:
            out.setdefault("offer_price_instruction", next(iter(instructions)))
            for row in cards:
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
    raw = deepcopy(observations)
    selected = {str(i) for i in selected_ids} if selected_ids is not None else None
    if selected:
        for value in raw.values():
            if "candidate_index" in value:
                value["candidate_index"] = [r for r in value["candidate_index"] if str(r.get("listing_id")) in selected]
    out = {source: model_tool_view(value, detail_limit=not bool(selected)) for source, value in raw.items()}
    for value in out.values():
        # Only a guarded, already-frozen final selection may narrow review cards.
        # Full observations still drive validation; normal planning keeps paging.
        if selected and "listings" in value:
            rows = value["listings"]
            value["listings"] = [r for r in rows if str(r.get("listing_id")) in selected]
            value["review_scope"] = {"selection_frozen": True, "unselected_cards_omitted": len(rows) - len(value["listings"])}
        if selected and "exploration_candidates" in value:
            value["exploration_candidates"] = [r for r in value["exploration_candidates"] if str(r.get("listing_id")) in selected]
            value["exploration_candidate_ids"] = [i for i in value.get("exploration_candidate_ids", []) if str(i) in selected]
        if "route_observations" in value:
            value["route_observations"] = [
                {key: row[key] for key in ("source_id", "status", "listing", "reference_minutes", "reference_goal_comparison", "hard_doorstep_compliance") if key in row}
                for row in value["route_observations"]
            ]  # authoritative per-child source remains separately available
    return out

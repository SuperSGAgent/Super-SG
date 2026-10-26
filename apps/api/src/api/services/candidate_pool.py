"""Rental-only comparison readiness, not a second matcher or need editor."""
from typing import Literal

from pydantic import BaseModel, ConfigDict

from api.domain.preference_identity import state_identity

COMPARISON_BATCH = 4  # Existing CompareCommutes bound, not a new provider quota.


class ExplorationGate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    action: Literal["advance", "compose"]
    reason: str


def exploration_gate(pool, *, extended, tools_remaining, seconds_remaining,
                     tokens_remaining, final_author_available, control_allows_work):
    """Budget admission, not permission to extend the serving release limits."""
    reason = (
        "control_or_rejection_blocks_discovery" if not control_allows_work else
        "no_current_comparison" if pool is None else
        pool.stop_reason if pool.stop_reason == "enough_comparable_reference_options" else
        "current_worklist_exhausted_evidence_pending" if not pool.remaining_unmeasured else
        "bounded_comparison_evidence_pending" if extended else
        "final_answer_call_reserved" if not final_author_available else
        "tool_budget_reserved" if tools_remaining < 2 else
        "token_budget_reserved_for_answer" if tokens_remaining <= 9000 else
        # Existing 12s final-author reserve + 7s bounded read + 1s handoff.
        "time_budget_reserved_for_answer" if seconds_remaining < 20 else None
    )
    return ExplorationGate(action="compose" if reason else "advance",
        reason=reason or "insufficient_comparable_reference_options")


class PoolCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    listing_id: str
    price: Literal["comparable_advertisement", "unknown"]
    hard_conditions: Literal["conflict", "no_known_conflict"]
    commute: Literal["within_reference_goal", "over_reference_goal", "measured", "failed", "unmeasured"]
    reference_minutes: float | None = None
    unresolved_fields: tuple[str, ...] = ()
    doorstep_compliance: Literal["unknown"] = "unknown"
    current_availability: Literal["not_checked"] = "not_checked"


class PoolAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    total_candidates: int
    checked_routes: int
    previously_checked_routes: int
    remaining_unmeasured: int
    disposition: Literal["empty_inventory", "incomplete_comparison", "evidence_pending", "reference_options", "outside_reference_goal", "known_conflicts"]
    candidates: tuple[PoolCandidate, ...]
    continuation_ids: tuple[str, ...]
    comparable_reference_options: int = 0
    stop_reason: str | None = None
    nearer_pending_ids: tuple[str, ...] = ()
    instruction: str = (
        "A budget cap is not cheapest-first or a spending target. Compare evidenced comfort upgrades "
        "and economical alternatives; higher rent alone proves no benefit. User priorities win. "
        "Compare the pool, not only the first draft choice. Read each offer's source restrictions "
        "(occupancy, tenant restrictions, landlord co-residence, cooking, charges) before selecting. "
        "Unknown tenant attributes must not be inferred. State useful measured reference travel "
        "with endpoints and common assumptions once; missing access does not erase the measurement. "
        "No reference/price match certifies vacancy or doorstep compliance. Unmeasured/failed is not unsuitable. "
        "Consider nearer_pending_ids when commute is the user's priority, explaining useful tradeoffs "
        "between nearer unknown-price leads and farther priced options. An unknown price cannot prove "
        "dominance. A request for NEW alternatives need not repeat an already discussed pending lead. "
        "If incomplete, continue within budget or explain current coverage; never claim market-wide absence. "
        "If none fit, separate missing evidence from actual conflicts. Soft misses may rank lower without "
        "changing needs. Keep hard limits; offer only evidenced labelled near misses or ask one concrete "
        "permission to change a bound. Do not invent numbers, rewrite needs or promise monitoring."
    )


def route_ledger(tools):
    identity = state_identity(tools.state)
    ledger = {}
    for observation in tools.observations.values():
        if observation.get("preference_identity") != identity:
            continue
        listing_id = observation.get("listing", {}).get("listing_id")
        if listing_id and observation.get("tool") == "commute.check":
            previous = ledger.get(listing_id, {})
            if not (previous.get("verified_route") or previous.get("measured_reference_route")) or observation.get("verified_route") or observation.get("measured_reference_route"):
                ledger[listing_id] = observation
    return ledger


def comparable(row):
    return row.monthly_rent_sgd is not None and not row.hard_failure_reasons


def admission(row, tools):
    if hasattr(tools, "decision"):
        return tools.decision(row)
    from api.domain.rental_decision import decision_evidence
    return decision_evidence(row, tools.state, reports=getattr(tools, "user_reports", ()))


def previously_detailed_ids(tools):
    """Exploration coverage survives soft changes; it is not suitability reuse."""
    if not getattr(tools, "discovery_advance", False) or getattr(tools, "context_reset", False):
        return set()
    from api.domain.candidate_discovery import discovery_identity
    projection = getattr(tools.search_result, "projection", None)
    catalog = projection.catalog_revision if projection else None
    return {str(i) for i in getattr(tools, "baseline_listing_ids", ())} | {str(i) for h in getattr(tools, "discovery_history", ())
            if h.preference_identity == discovery_identity(tools.state) and h.catalog_revision == catalog
            for i in h.detailed_listing_ids}


def previously_displayed_ids(tools):
    """User novelty excludes shown choices, not a whole internal read page."""
    if not getattr(tools, "discovery_advance", False) or getattr(tools, "context_reset", False):
        return set()
    return {str(i) for i in getattr(tools, "baseline_listing_ids", ())}


def shortlist_rows(tools, *, limit=4):
    """Expose useful whole-pool alternatives, never route a hidden/foreign ID."""
    from api.domain.advisor_ranking import prioritize_proximity, proximity_tier
    from api.domain.room_quality import comfort_key, recorded_budget_risk
    attempted = route_ledger(tools)
    prior = historical_ids(tools)
    displayed = previously_displayed_ids(tools)
    safe = [r for r in tools.search_result.listings
            if admission(r, tools).automatic_route != "excluded_known_conflict"
            and getattr(getattr(r, "advisor_evidence", None), "monthly_status", None) != "conflict"
            and str(r.listing_id) not in displayed
            and str(r.listing_id) not in attempted]
    rows = safe
    near = prioritize_proximity(tools.state)
    economy = any(p.field.value == "priority" and p.value == "price" for p in tools.state.values)
    order = {r.listing_id: i for i, r in enumerate(rows)}
    ranked = sorted(rows, key=lambda r: (
        proximity_tier(r) if near else 0,
        recorded_budget_risk(r, tools.state),
        not comparable(r),
        r.monthly_rent_sgd if economy and comparable(r) else 0,
        comfort_key(r) if not economy else (),
        str(r.listing_id) in prior if not near else False,
        order[r.listing_id],
    ))
    # Re-read current sources; never reuse historical price/route measurements.
    baseline = set(getattr(tools, "baseline_listing_ids", ()))
    retained = ([r for r in safe if r.listing_id in baseline][:min(2, limit)]
        if not getattr(tools, "discovery_advance", False) and not getattr(tools, "context_reset", False) else [])
    return (retained + [r for r in ranked if r not in retained])[:limit]


def historical_ids(tools):
    if getattr(tools, "context_reset", False):
        return set()
    projection = getattr(tools.search_result, "projection", None)
    catalog = projection.catalog_revision if projection else None
    return {str(i) for h in getattr(tools, "comparison_history", ())
            if h.preference_identity == state_identity(tools.state) and h.catalog_revision == catalog
            for i in h.listing_ids}


def assessment(tools):
    if getattr(tools, 'search_is_partial', False) or tools.search_result is None or tools.search_identity != state_identity(tools.state):
        return None
    ledger = route_ledger(tools)
    prior = historical_ids(tools)
    candidates = []
    for row in tools.search_result.listings:
        listing_id = str(row.listing_id)
        observation = ledger.get(listing_id)
        measured = observation and (observation.get("verified_route") or observation.get("measured_reference_route"))
        comparison = observation.get("reference_goal_comparison") if observation else None
        status = (comparison if comparison in {"within_reference_goal", "over_reference_goal"} else "measured") if measured else "failed" if observation else "unmeasured"
        decision = admission(row, tools)
        candidates.append(PoolCandidate(listing_id=listing_id,
            price="comparable_advertisement" if comparable(row) else "unknown",
            hard_conditions="conflict" if decision.automatic_route == "excluded_known_conflict" else "no_known_conflict",
            commute=status, reference_minutes=observation.get("reference_minutes") if measured else None,
            unresolved_fields=tuple(getattr(row, "missing_fields", ()))))
    pending = tuple(c.listing_id for c in candidates if c.commute == "unmeasured" and c.hard_conditions != "conflict" and c.listing_id not in prior)
    usable = [c for c in candidates if c.hard_conditions != "conflict"]
    disposition = ("empty_inventory" if not candidates else "known_conflicts" if not usable else "reference_options" if any(c.commute in {"within_reference_goal", "measured"} for c in usable)
        else "incomplete_comparison" if pending else "outside_reference_goal" if usable and all(c.commute == "over_reference_goal" for c in usable)
        else "evidence_pending")
    # Only bounded detailed ledger goes to the model; counts retain entire pool.
    checked = [c for c in candidates if c.commute != "unmeasured"]
    useful = sum(c.price == "comparable_advertisement" and c.hard_conditions != "conflict"
                 and c.commute in {"within_reference_goal", "measured"} for c in candidates)
    near = [c for c in candidates if c.hard_conditions != "conflict" and c.reference_minutes is not None
            and c.commute in {"within_reference_goal", "measured"}]
    priced_minutes = [c.reference_minutes for c in near if c.price == "comparable_advertisement"]
    nearer_pending = tuple(c.listing_id for c in near if c.price == "unknown"
        and priced_minutes and c.reference_minutes + 5 <= min(priced_minutes))
    stop = ("enough_comparable_reference_options" if useful >= 2 and not nearer_pending else
            "all_current_candidates_have_known_conflicts" if not usable and candidates else
            "current_worklist_exhausted_evidence_pending" if not pending else
            getattr(tools, "exploration_stop_reason", None))
    return PoolAssessment(total_candidates=len(candidates), checked_routes=len(checked),
        previously_checked_routes=sum(c.listing_id in prior for c in candidates),
        remaining_unmeasured=len(pending), disposition=disposition,
        candidates=tuple(checked[:12]), continuation_ids=pending[:COMPARISON_BATCH],
        comparable_reference_options=useful, stop_reason=stop, nearer_pending_ids=nearer_pending)


def unaddressed_priority_tradeoffs(answer, tools):
    """Audit a preference tradeoff; unknown-price options cannot prove dominance.

    Never abort a useful response for omitting a pending alternative. Hard
    validity/ownership/amount invariants are enforced separately.
    """
    if not answer.listing_ids or not any(p.field.value == "priority" and p.value == "commute" for p in tools.state.values):
        return ()
    pool = assessment(tools)
    if pool is None or not pool.nearer_pending_ids:
        return ()
    covered = {str(i) for i in answer.listing_ids}
    # A generic batch/search citation is not proof that its nearer member was
    # actually addressed. Bound measured reply occurrences are validated first.
    for ref in getattr(answer, "travel_references", ()):
        ids = tools.source_listing_ids.get(ref.source, ()) if ref.source else ()
        if len(ids) == 1:
            covered.update(str(i) for i in ids)
    return tuple(i for i in pool.nearer_pending_ids if i not in covered and i not in previously_displayed_ids(tools))


def comparison_ids(answer, tools):
    """Fill an initial lead into a bounded observed shortlist; never retry attempts."""
    rows = tools.search_result.listings
    available = {r.listing_id for r in rows}
    if not set(answer.listing_ids) <= available & tools.observed_listing_ids:
        return ()
    attempted = route_ledger(tools)
    # Existing model-ranked source evidence remains the ordering authority.
    displayed = previously_displayed_ids(tools)
    eligible = [r for r in rows if admission(r, tools).automatic_route != "excluded_known_conflict" and r.listing_id in tools.observed_listing_ids
                and str(r.listing_id) not in displayed
                and getattr(getattr(r, "advisor_evidence", None), "monthly_status", None) != "conflict"]
    def locality(row):
        return any(reason.code in {"DESTINATION_COARSE_HINT", "DESTINATION_PRECISE_NEARBY", "DESTINATION_REFERENCE_NEARBY", "DESTINATION_REFERENCE_REACHABLE"}
                   for reason in getattr(row, "match_reasons", ()))
    # Exploration uses source-linked destination hints ahead of remote known
    # prices. This neither verifies travel nor drops unknown/remote candidates.
    from api.domain.advisor_ranking import prioritize_proximity, proximity_tier
    alternate_priority = any(v.field.value == "priority" and v.value in {"price", "comfort"} for v in tools.state.values)
    preferred = sorted(eligible, key=lambda r: (proximity_tier(r), not comparable(r))) if prioritize_proximity(tools.state) or not alternate_priority else eligible
    if hasattr(tools, 'decision'):
        # The actual adapter exposes this evidence-backed full-pool shortlist
        # in its search result before asking the workflow to measure its IDs.
        exposed = [r for r in shortlist_rows(tools) if r in eligible]
        preferred = exposed + [r for r in preferred if r not in exposed]
    ordered = list(dict.fromkeys([*answer.listing_ids, *(r.listing_id for r in preferred)]))
    from api.domain.room_quality import comfort_key, comparable_monthly
    economy = any(v.field.value == "priority" and v.value == "price" for v in tools.state.values)
    if preferred and not economy and not locality(preferred[0]):
        comfort = min(preferred, key=comfort_key)
        if comfort_key(comfort) < comfort_key(preferred[0]):
            # Discovery only: an unpriced comfort lead is still price-unknown,
            # not an affordable upgrade. Preserve all explicit model leads.
            ordered.insert(len(answer.listing_ids), comfort.listing_id)
            ordered = list(dict.fromkeys(ordered))
    comparable_rows = [r for r in preferred if comparable_monthly(r) is not None]
    if comparable_rows and len(ordered) >= COMPARISON_BATCH and not any(locality(r) for r in preferred[:COMPARISON_BATCH]):
        economical = min(comparable_rows, key=comparable_monthly)
        if economical.listing_id not in ordered[:COMPARISON_BATCH]:
            ordered.insert(max(len(answer.listing_ids), COMPARISON_BATCH - 1), economical.listing_id)
    safe = {r.listing_id for r in eligible}
    checked = sum(str(i) in attempted for i in safe)
    room = COMPARISON_BATCH if getattr(tools, "exploration_extended", False) else max(0, COMPARISON_BATCH - checked)
    pending = tuple(i for i in ordered if i in safe and str(i) not in attempted)
    unseen = tuple(i for i in pending if str(i) not in historical_ids(tools))
    if prioritize_proximity(tools.state):
        return pending[:room]  # A checked but undisplayed near lead beats a fresh remote ad.
    return (unseen or pending)[:room]

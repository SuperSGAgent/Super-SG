"""Rental-only comparison readiness, not a second matcher or need editor."""
from typing import Literal

from pydantic import BaseModel, ConfigDict

from api.domain.preference_identity import state_identity
from api.domain.rental_user_choices import user_choice_projection_scope

COMPARISON_BATCH = 4  # Existing CompareCommutes bound, not a new provider quota.


class ExplorationGate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    action: Literal["advance", "compose"]
    reason: str


from api.domain.rental_progressive import ComparisonCoverage


class DecisionSufficiency(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    sufficient: bool
    reason: str
    scope: str = "current_authorized_worklist_not_global_optimum"
    missing_evidence: tuple[str, ...] = ()


class ExecutionAllowance(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tools_remaining: int
    seconds_remaining: float
    tokens_remaining: int
    final_author_available: bool
    control_allows_work: bool
    extended: bool


class ComparisonDeliveryStatus(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    status: Literal["complete", "partial", "not_applicable"]
    checked_count: int = 0
    requested_count: int = 0
    reason: str
    execution_stop_reason: str | None = None
    missing_evidence: tuple[str, ...] = ()
    scope: str = "current_authorized_worklist_not_global_optimum"


def record_comparison_coverage(tools, call, result):
    """Retain a current batch's continuation without inventing another call."""
    coverage = result.get("coverage") or {}
    continuation = result.get("continuation") or {}
    identity = state_identity(tools.state)
    prior = current_coverage(tools)
    ids = tuple(str(key) for key in call.listing_ids)
    pending = tuple(key for key in prior.listing_ids if key not in {*prior.attempted_ids, *prior.excluded_ids}) if prior else ()
    same = bool(prior and (ids and prior.listing_ids
        and ids == pending[:len(ids)]
        or not ids and not prior.listing_ids and call.offset and call.offset == prior.next_offset))
    requested = prior.requested_count if same else (max(0, len(ids) - call.offset) if ids else min(
        max(0, coverage.get("candidate_total", 0) - call.offset), call.limit))
    attempted = tuple(dict.fromkeys((*(prior.attempted_ids if same else ()),
        *coverage.get("attempted_ids", ()))))
    excluded = tuple(dict.fromkeys((*(prior.excluded_ids if same else ()),
        *(str(row["listing_id"]) for row in result.get("excluded_before_measurement", ())
          if row.get("listing_id") and str(row["listing_id"]) in (prior.listing_ids if same else ids)))))
    checked = len(attempted)
    next_offset = checked if ids else continuation.get("next_offset")
    unfinished = checked + len(excluded) < requested
    failure = result.get("blocked_reason") or (result.get("code") if result.get("status") == "failed" else None)
    tools.comparison_worklist = ComparisonCoverage(listing_ids=prior.listing_ids if same else ids,
        requested_count=requested, checked_count=checked, attempted_ids=attempted, excluded_ids=excluded,
        next_offset=next_offset if unfinished else None,
        continuation_available=unfinished and continuation.get("available") is True,
        batch_stop_reason=failure or ("batch_time_reserved_for_answer" if unfinished else None),
        preference_identity=identity, catalog_revision=_catalog_revision(tools))
    if result.get("blocked_reason") or result.get("status") == "failed":
        tools.exploration_stop_reason = result.get("blocked_reason") or result.get("code") or "route_evidence_unavailable"


def _catalog_revision(tools):
    return getattr(getattr(getattr(tools, "search_result", None), "projection", None), "catalog_revision", None)


def current_coverage(tools):
    coverage = getattr(tools, "comparison_worklist", None)
    return coverage if coverage and coverage.preference_identity == state_identity(tools.state) \
        and coverage.catalog_revision == _catalog_revision(tools) else None


def decision_sufficiency(pool, coverage=None):
    if pool is None:
        return DecisionSufficiency(sufficient=False, reason="no_current_comparison")
    if coverage and coverage.checked_count + len(coverage.excluded_ids) < coverage.requested_count:
        return DecisionSufficiency(sufficient=False, reason="authorized_worklist_unfinished",
            missing_evidence=("remaining_authorized_reference_comparisons",))
    if pool.nearer_pending_ids:
        return DecisionSufficiency(sufficient=False, reason="priority_tradeoff_unresolved",
            missing_evidence=("nearer_measured_offer_price_or_tradeoff",))
    if pool.comparable_reference_options >= pool.requested_comparison_count:
        # Completing the explicitly bounded authorized investigation can suffice;
        # this is neither an obligation to route the inventory nor global best-two.
        if coverage and coverage.requested_count and coverage.checked_count + len(coverage.excluded_ids) >= coverage.requested_count:
            return DecisionSufficiency(sufficient=True, reason="authorized_scope_compared")
        if not pool.remaining_unmeasured:
            return DecisionSufficiency(sufficient=True, reason="current_actionable_scope_compared")
    return DecisionSufficiency(sufficient=False, reason="comparison_evidence_incomplete",
        missing_evidence=("sufficient_current_comparable_options",))


def comparison_delivery_status(tools):
    """One renderer-facing status for normal, compact and recovery delivery."""
    from api.domain.rental_route_work import route_work_policy
    if route_work_policy(tools).deferred:
        return ComparisonDeliveryStatus(status='partial', reason='route_work_deferred',
            missing_evidence=('deferred_commute_evidence',), execution_stop_reason='ROUTE.WORK_DEFERRED')
    pool = assessment(tools)
    coverage = current_coverage(tools)
    if pool is None:
        return ComparisonDeliveryStatus(status="not_applicable", reason="no_current_comparison")
    sufficient = decision_sufficiency(pool, coverage)
    return ComparisonDeliveryStatus(status="complete" if sufficient.sufficient else "partial",
        checked_count=coverage.checked_count if coverage else pool.checked_routes,
        requested_count=coverage.requested_count if coverage else 0,
        reason=sufficient.reason, execution_stop_reason=getattr(tools, "exploration_stop_reason", None),
        missing_evidence=sufficient.missing_evidence, scope=sufficient.scope)


def continuation_call(tools):
    """Only the unattempted tail of this same authorized list, never new IDs."""
    from uuid import UUID

    from api.domain.conversation_agent import CompareCommutes
    coverage = current_coverage(tools)
    if (not coverage or not coverage.continuation_available or coverage.next_offset is None):
        return None
    remaining = min(COMPARISON_BATCH, coverage.requested_count - coverage.checked_count - len(coverage.excluded_ids))
    # The existing typed tool forbids explicit IDs plus offset. Continue by
    # sending only the original unattempted suffix, not by weakening that guard.
    ids = tuple(key for key in coverage.listing_ids
        if key not in {*coverage.attempted_ids, *coverage.excluded_ids})[:remaining]
    return CompareCommutes(tool="commute.compare", listing_ids=tuple(UUID(key) for key in ids),
        offset=0 if ids else coverage.next_offset, limit=remaining)


def assess_execution(tools, *, extended, tools_remaining, seconds_remaining,
                     tokens_remaining, final_author_available, control_allows_work):
    """One budget snapshot and sufficiency decision, independent of the author."""
    allowance = ExecutionAllowance(extended=extended, tools_remaining=tools_remaining,
        seconds_remaining=seconds_remaining, tokens_remaining=tokens_remaining,
        final_author_available=final_author_available, control_allows_work=control_allows_work)
    tools.comparison_execution_allowance = allowance
    gate = exploration_gate(assessment(tools), coverage=current_coverage(tools),
        **allowance.model_dump())
    coverage = current_coverage(tools)
    failure = coverage.batch_stop_reason if coverage else None
    if failure and failure != "batch_time_reserved_for_answer":
        tools.exploration_stop_reason = failure
    elif gate.action == "compose":
        tools.exploration_stop_reason = gate.reason
    return gate


def exploration_gate(pool, *, extended, tools_remaining, seconds_remaining,
                     tokens_remaining, final_author_available, control_allows_work, coverage=None):
    """Budget admission, not permission to extend the serving release limits."""
    reason = (
        "control_or_rejection_blocks_discovery" if not control_allows_work else
        "no_current_comparison" if pool is None else
        "authorized_scope_compared" if decision_sufficiency(pool, coverage).sufficient else
        "final_answer_call_reserved" if not final_author_available else
        "tool_budget_reserved" if tools_remaining < (1 if coverage and coverage.continuation_available else 2) else
        "token_budget_reserved_for_answer" if tokens_remaining <= 9000 else
        # Existing 12s final-author reserve + 7s bounded read + 1s handoff.
        "time_budget_reserved_for_answer" if seconds_remaining < 20 else
        # `extended` limits NEW discovery, not progress through the already
        # authorized worklist. Each tail still spends an original tool slot.
        "bounded_comparison_evidence_pending" if extended and not (coverage and coverage.continuation_available) else
        "current_worklist_exhausted_evidence_pending" if not pool.remaining_unmeasured else None
    )
    return ExplorationGate(action="compose" if reason else "advance",
        reason=reason or "insufficient_comparable_reference_options")


class PoolCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    listing_id: str
    price: Literal["comparable_advertisement", "unknown"]
    hard_conditions: Literal["conflict", "needs_clarification", "no_known_conflict"]
    commute: Literal["within_reference_goal", "over_reference_goal", "measured", "failed", "unmeasured"]
    reference_minutes: float | None = None
    unresolved_fields: tuple[str, ...] = ()
    doorstep_compliance: Literal["unknown"] = "unknown"
    current_availability: Literal["not_checked"] = "not_checked"
    measurement_allowed: bool = False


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
    requested_comparison_count: int = 2
    stop_reason: str | None = None
    nearer_pending_ids: tuple[str, ...] = ()
    coverage: ComparisonCoverage | None = None
    decision_sufficiency: DecisionSufficiency | None = None
    execution_allowance: ExecutionAllowance | None = None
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


def current_price(row, tools):
    decision = admission(row, tools)
    return decision.comparable_monthly_total if decision.price_status == 'comparable' else None


def comparable(row, tools=None):
    if tools is not None:
        return current_price(row, tools) is not None
    return row.monthly_rent_sgd is not None and not row.hard_failure_reasons


def priced_tradeoff(row, state, *, tools=None):
    """Reserve for a coherent amount inside the cap, never a spending target."""
    from decimal import Decimal

    from api.domain.preferences import PreferenceField as F
    if tools is not None:
        decision = admission(row, tools)
        return decision.price_status == 'comparable' and decision.eligibility != 'excluded'
    if not comparable(row):
        return False
    values = {v.field: v.value for v in state.values}
    cap = values.get(F.TWO_OCCUPANT_BUDGET) if values.get(F.HOUSEHOLD_OCCUPANTS) == 2 else None
    if cap is None:
        cap = values.get(F.BUDGET_MAX_MONTHLY_SGD)
    if cap is None:
        cap = values.get(F.BUDGET_TARGET_MONTHLY_SGD)
    return cap is None or Decimal(str(row.monthly_rent_sgd)) <= Decimal(str(cap))


def admission(row, tools):
    from api.services.rental_progressive_gate import decision_for
    return decision_for(row, tools)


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


def _deadline_rows(rows):
    from api.services.comparison_deadline import work_checkpoint
    for row in rows:
        work_checkpoint()
        yield row


@user_choice_projection_scope()
def shortlist_rows(tools, *, limit=4):
    """Expose useful whole-pool alternatives, never route a hidden/foreign ID."""
    from api.domain.advisor_ranking import prioritize_proximity, proximity_tier
    from api.domain.room_quality import comfort_key, recorded_budget_risk
    attempted = route_ledger(tools)
    prior = historical_ids(tools)
    from api.domain.candidate_discovery import discovery_identity
    catalog = getattr(getattr(tools.search_result, 'projection', None), 'catalog_revision', None)
    read_before = {str(key) for history in getattr(tools, 'discovery_history', ())
        if history.preference_identity == discovery_identity(tools.state) and history.catalog_revision == catalog
        for key in history.detailed_listing_ids} if getattr(tools, 'comparison_continuation', False) else set()
    displayed = previously_displayed_ids(tools)
    from api.services.rental_progressive_gate import measurement_allowed
    safe = [r for r in _deadline_rows(tools.search_result.listings)
            if measurement_allowed(r, tools)
            and getattr(getattr(r, "advisor_evidence", None), "monthly_status", None) != "conflict"
            and str(r.listing_id) not in displayed
            and str(r.listing_id) not in attempted]
    from api.services.rental_ad_families import likely_advertisement_family
    checked_rows = [row for row in _deadline_rows(tools.search_result.listings) if str(row.listing_id) in attempted]
    safe = [row for row in _deadline_rows(safe) if not any(likely_advertisement_family(row, old) for old in _deadline_rows(checked_rows))]
    rows = safe
    near = prioritize_proximity(tools.state)
    economy = any(p.field.value == "priority" and p.value == "price" for p in tools.state.values)
    order = {r.listing_id: i for i, r in enumerate(rows)}
    from api.services.comparison_deadline import work_checkpoint
    def rank_key(r):
        work_checkpoint()
        from api.domain.budget_value import listing_value_loss, target_budget
        if target_budget(tools.state) is not None:
            decision = admission(r, tools)
            loss = listing_value_loss(r, tools.state,
                evaluation=decision.candidate_evaluation, amount=current_price(r, tools))
            return (decision.eligibility != 'eligible', loss is None,
                current_price(r, tools) if economy and comparable(r, tools) else 0,
                loss if loss is not None else 0, proximity_tier(r) if near else 0,
                str(r.listing_id) in read_before, order[r.listing_id])
        return (
            proximity_tier(r) if near else 0,
            str(r.listing_id) in read_before,
            admission(r, tools).price_status != 'comparable',
            not comparable(r, tools),
            recorded_budget_risk(r, tools.state),
            current_price(r, tools) if economy and comparable(r, tools) else 0,
            comfort_key(r, state=tools.state) if not economy else (),
            str(r.listing_id) in prior if not near else False,
            order[r.listing_id],
        )
    ranked = sorted(_deadline_rows(rows), key=rank_key)
    work_checkpoint()
    # Re-read current sources; never reuse historical price/route measurements.
    baseline = set(getattr(tools, "baseline_listing_ids", ()))
    retained = ([r for r in safe if r.listing_id in baseline][:min(2, limit)]
        if not getattr(tools, "discovery_advance", False) and not getattr(tools, 'comparison_continuation', False)
        and not getattr(tools, "context_reset", False) else [])
    ordered = retained + [r for r in ranked if r not in retained]
    from api.services.rental_ad_families import diverse_rows
    ordered = diverse_rows(ordered, check_work=work_checkpoint)
    work_checkpoint()
    selected = ordered[:limit]
    # A whole near-only batch with unknown party/month pricing cannot answer
    # the budget question. Reserve at most one existing slot for the highest
    # ranked coherent-price tradeoff; retain the best nearby leads and do not
    # confuse this exploration with suitability or a permission to go over cap.
    if limit > 1 and len(selected) == limit and not any(comparable(r, tools) for r in selected):
        priced = next((r for r in ordered if priced_tradeoff(r, tools.state, tools=tools)), None)
        if priced is not None:
            selected[-1] = priced
    return selected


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
        locally_denied = observation and observation.get("reason") in {"ROUTE.CALL_BUDGET_EXHAUSTED", "ROUTE.CONCURRENCY_LIMIT"}
        status = (comparison if comparison in {"within_reference_goal", "over_reference_goal"} else "measured") if measured else "failed" if observation and not locally_denied else "unmeasured"
        decision = admission(row, tools)
        from api.services.rental_progressive_gate import measurement_allowed
        candidates.append(PoolCandidate(listing_id=listing_id,
            price="comparable_advertisement" if decision.price_status == 'comparable' else "unknown",
            hard_conditions="conflict" if decision.eligibility == "excluded" else "needs_clarification" if decision.eligibility == "needs_clarification" else "no_known_conflict",
            commute=status, reference_minutes=observation.get("reference_minutes") if measured else None,
            unresolved_fields=tuple(getattr(row, "missing_fields", ())),
            measurement_allowed=measurement_allowed(row, tools)))
    pending = tuple(c.listing_id for c in candidates if c.commute == "unmeasured" and c.measurement_allowed and c.listing_id not in prior and c.listing_id not in ledger)
    usable = [c for c in candidates if c.measurement_allowed]
    disposition = ("empty_inventory" if not candidates else "known_conflicts" if all(c.hard_conditions == "conflict" for c in candidates) else "evidence_pending" if not usable else "reference_options" if any(c.commute in {"within_reference_goal", "measured"} for c in usable)
        else "incomplete_comparison" if pending else "outside_reference_goal" if usable and all(c.commute == "over_reference_goal" for c in usable)
        else "evidence_pending")
    # Only bounded detailed ledger goes to the model; counts retain entire pool.
    checked = [c for c in candidates if c.commute != "unmeasured"]
    useful = sum(c.price == "comparable_advertisement" and c.hard_conditions == "no_known_conflict"
                 and c.commute in {"within_reference_goal", "measured"} for c in candidates)
    near = [c for c in candidates if c.measurement_allowed and c.reference_minutes is not None
            and c.commute in {"within_reference_goal", "measured"}]
    priced_minutes = [c.reference_minutes for c in near if c.price == "comparable_advertisement"]
    nearer_pending = tuple(c.listing_id for c in near if c.price == "unknown"
        and priced_minutes and c.reference_minutes + 5 <= min(priced_minutes))
    stop = (getattr(tools, "exploration_stop_reason", None) or
            ("all_current_candidates_have_known_conflicts" if candidates and all(c.hard_conditions == "conflict" for c in candidates) else
             "current_worklist_exhausted_evidence_pending" if not pending else None))
    from api.services.rental_task_lifecycle import selection_request
    requested = selection_request(tools)
    pool = PoolAssessment(total_candidates=len(candidates), checked_routes=len(checked),
        previously_checked_routes=sum(c.listing_id in prior for c in candidates),
        remaining_unmeasured=len(pending), disposition=disposition,
        candidates=tuple(checked[:12]), continuation_ids=pending[:COMPARISON_BATCH],
        comparable_reference_options=useful, stop_reason=stop, nearer_pending_ids=nearer_pending,
        requested_comparison_count=requested.count if requested else 2)
    coverage = current_coverage(tools)
    return pool.model_copy(update={"coverage": coverage,
        "decision_sufficiency": decision_sufficiency(pool, coverage),
        "execution_allowance": getattr(tools, "comparison_execution_allowance", None)})


def unaddressed_priority_tradeoffs(answer, tools):
    """Audit a preference tradeoff; unknown-price options cannot prove dominance.

    Never abort a useful response for omitting a pending alternative. Hard
    validity/ownership/amount invariants are enforced separately.
    """
    from api.domain.rental_portfolio_selection import objective_for_state
    if not answer.listing_ids or objective_for_state(tools.state, count=len(answer.listing_ids)).priority != 'commute':
        return ()
    selection_misses = ()
    from api.services.rental_advice_delivery import automatic_personal_scope
    if automatic_personal_scope(tools):
        from api.services.rental_advice_delivery import source_advice_projection
        projection = source_advice_projection(tools, listing_ids=answer.listing_ids)
        if projection and projection.selection_decision:
            selected = {str(key) for key in answer.listing_ids}
            selection_misses = tuple(key for key in projection.selection_decision.selected_ids if key not in selected)
    pool = assessment(tools)
    if pool is None or not pool.nearer_pending_ids:
        return selection_misses
    covered = {str(i) for i in answer.listing_ids}
    # A generic batch/search citation is not proof that its nearer member was
    # actually addressed. Bound measured reply occurrences are validated first.
    for ref in getattr(answer, "travel_references", ()):
        ids = tools.source_listing_ids.get(ref.source, ()) if ref.source else ()
        if len(ids) == 1:
            covered.update(str(i) for i in ids)
    return tuple(dict.fromkeys((*selection_misses,
        *(i for i in pool.nearer_pending_ids if i not in covered and i not in previously_displayed_ids(tools)))))


def comparison_ids(answer, tools):
    """Fill an initial lead into a bounded observed shortlist; never retry attempts."""
    rows = tools.search_result.listings
    available = {r.listing_id for r in rows}
    if not set(answer.listing_ids) <= available & tools.observed_listing_ids:
        return ()
    attempted = route_ledger(tools)
    # Existing model-ranked source evidence remains the ordering authority.
    displayed = previously_displayed_ids(tools)
    from api.services.rental_progressive_gate import measurement_allowed
    eligible = [r for r in rows if measurement_allowed(r, tools) and r.listing_id in tools.observed_listing_ids
                and str(r.listing_id) not in displayed
                and getattr(getattr(r, "advisor_evidence", None), "monthly_status", None) != "conflict"]
    def locality(row):
        return any(reason.code in {"DESTINATION_COARSE_HINT", "DESTINATION_PRECISE_NEARBY", "DESTINATION_REFERENCE_NEARBY", "DESTINATION_REFERENCE_REACHABLE"}
                   for reason in getattr(row, "match_reasons", ()))
    # Exploration uses source-linked destination hints ahead of remote known
    # prices. This neither verifies travel nor drops unknown/remote candidates.
    from api.domain.advisor_ranking import prioritize_proximity, proximity_tier
    alternate_priority = any(v.field.value == "priority" and v.value in {"price", "comfort"} for v in tools.state.values)
    preferred = sorted(eligible, key=lambda r: (proximity_tier(r), not comparable(r, tools))) if prioritize_proximity(tools.state) or not alternate_priority else eligible
    if hasattr(tools, 'decision'):
        # The actual adapter exposes this evidence-backed full-pool shortlist
        # in its search result before asking the workflow to measure its IDs.
        exposed = [r for r in shortlist_rows(tools) if r in eligible]
        preferred = exposed + [r for r in preferred if r not in exposed]
    ordered = list(dict.fromkeys([*answer.listing_ids, *(r.listing_id for r in preferred)]))
    from api.domain.room_quality import comfort_key
    economy = any(v.field.value == "priority" and v.value == "price" for v in tools.state.values)
    if preferred and not economy and not locality(preferred[0]):
        comfort = min(preferred, key=lambda row: comfort_key(row, state=tools.state))
        if comfort_key(comfort, state=tools.state) < comfort_key(preferred[0], state=tools.state):
            # Discovery only: an unpriced comfort lead is still price-unknown,
            # not an affordable upgrade. Preserve all explicit model leads.
            ordered.insert(len(answer.listing_ids), comfort.listing_id)
            ordered = list(dict.fromkeys(ordered))
    by_id = {r.listing_id: r for r in eligible}
    if len(answer.listing_ids) < COMPARISON_BATCH and len(ordered) >= COMPARISON_BATCH:
        # Prefer the existing quality/locality order, not the cheapest amount.
        # Explicit draft selections retain their slots; no hidden/unseen IDs.
        priced_options = [r for r in preferred if priced_tradeoff(r, tools.state, tools=tools)]
        has_priced = any(comparable(by_id[i], tools) for i in ordered[:COMPARISON_BATCH] if i in by_id)
        priced = next(iter(priced_options), None)
        if has_priced:
            # Keep the existing economical CONTRAST alongside comfort upgrades
            # when no proximity preference is being served. This is one option
            # to compare, not cheapest-first ranking or an automatic winner.
            priced = (min(priced_options, key=lambda r: current_price(r, tools))
                if priced_options and not any(locality(r) for r in preferred[:COMPARISON_BATCH]) else None)
        if priced and priced.listing_id not in ordered[:COMPARISON_BATCH]:
            ordered.insert(max(len(answer.listing_ids), COMPARISON_BATCH - 1), priced.listing_id)
    safe = {r.listing_id for r in eligible}
    checked = sum(str(i) in attempted for i in safe)
    room = COMPARISON_BATCH if getattr(tools, "exploration_extended", False) else max(0, COMPARISON_BATCH - checked)
    from api.services.rental_ad_families import diverse_rows
    checked_rows = [row for row in rows if str(row.listing_id) in attempted]
    pending = tuple(row.listing_id for row in diverse_rows(
        [*checked_rows, *(by_id[i] for i in ordered if i in safe and str(i) not in attempted)])
        if str(row.listing_id) not in attempted)
    unseen = tuple(i for i in pending if str(i) not in historical_ids(tools))
    if prioritize_proximity(tools.state):
        return pending[:room]  # A checked but undisplayed near lead beats a fresh remote ad.
    return (unseen or pending)[:room]

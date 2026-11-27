"""Versioned evidence-first ranking. No SQL, provider calls or mutable state."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field

from api.domain.candidate_evaluation import CandidateEvaluation, CriterionEvaluation
from api.domain.preferences import (
    ROOM_BOOLEAN_FIELDS,
    PreferenceImportance,
    redundant_cooking_policy,
    whole_unit_capacity_covers_two,
)
from api.domain.preferences import PreferenceField as F
from api.domain.room_quality import value_key
from api.domain.screening import DecisionStatus as D

if TYPE_CHECKING:
    from api.domain.preferences import PreferenceState
    from api.domain.search import ListingSearchResult, SearchListing


RANKING_VERSION = "advisor-ranking-v6"
SCORE_VERSION = "advisor-ordinal-v1"
WEIGHTS = {"primary": 3, "important": 2, "nice_to_have": 1}
ALIASES = {
    "budget": F.BUDGET_MAX_MONTHLY_SGD,
    "budget_target": F.BUDGET_TARGET_MONTHLY_SGD,
    "two_person_budget": F.TWO_OCCUPANT_BUDGET,
    "bedrooms": F.BEDROOMS_MINIMUM,
    "furnishing": F.FURNISHING,
    "occupants": F.HOUSEHOLD_OCCUPANTS,
    "property_type": F.PROPERTY_TYPE,
    "move_in": F.MOVE_IN_DATE_RANGE,
    "budget_utilities": F.UTILITIES_INCLUDED_REQUIRED,
}
CONTEXT_FIELDS = {
    F.PRIORITY,
    F.DESTINATION_SCHOOL,
    F.DESTINATION_WORKPLACE,
    F.DESTINATION_FREQUENT,
    F.COMMUTE_FREQUENCY,
    F.HOUSEHOLD_PETS,
    F.COMMUTE_MODE,
    F.COMMUTE_TIME_SEMANTICS,
    F.COMMUTE_TIME_WINDOW,
    F.COMMUTE_RECURRING_SCHEDULE,
}


def preference_field(criterion_id):
    name = criterion_id.removeprefix("preference:")
    if name in ALIASES:
        return ALIASES[name]
    try:
        return F(name)
    except ValueError:
        return None


def evaluate_screened_candidate(state, listing, *, catalog_revision):
    """Ranking consumes one producer result; never requalifies raw fields."""
    from api.domain.rental_decision import assessment_is_current, decision_evidence
    decision = getattr(listing, "candidate_assessment", None)
    if not assessment_is_current(decision, listing, state):
        decision = decision_evidence(listing, state, catalog_revision=catalog_revision)
    if decision.assessment_context.catalog_revision != catalog_revision:
        raise ValueError("CANDIDATE_ASSESSMENT_CATALOG_MISMATCH")
    return decision.candidate_evaluation


def _project_assessment_evaluation(
    state, listing, shared_decision, *, catalog_revision
) -> CandidateEvaluation:
    """Adapt authoritative screening, retaining unknown and synthetic safeguards.

    Existing screening owns domain-specific text/price/capacity comparisons; this
    adapter does not recompare normalized facts using unsafe generic equality.
    """
    screening = shared_decision.screening_result
    preferences = {v.field: v for v in state.values}
    rows = []
    for decision in screening.decisions:
        field = preference_field(decision.criterion_id)
        if field is None:
            continue  # intrinsic safeguards still participate in grouping below
        pref = preferences.get(field)
        result = (
            "pass"
            if decision.status in {D.HARD_PASS, D.SOFT_MATCH}
            else "fail"
            if decision.status in {D.HARD_FAIL, D.SOFT_MISS}
            else "unknown"
        )
        rows.append(
            CriterionEvaluation(
                criterion=field,
                result=result,
                severity="hard" if decision.kind.value == "HARD" else "soft",
                importance=pref.importance if pref else PreferenceImportance.IMPORTANT,
                evidence_ref=decision.evidence.normalization_provenance_reference,
                reason_code=decision.reason_code.value,
                fact_revision=str(listing.observation_id),
                freshness="current" if result != "unknown" else "unknown",
            )
        )
    location = preferences.get(F.LOCATION_AREA)
    if location is not None:
        codes = {r.code for r in getattr(listing, "match_reasons", ())}
        result = (
            "pass"
            if codes & {"LOCATION_MATCHED", "SOFT_LOCATION_MATCHED"}
            else "fail"
            if "SOFT_LOCATION_MISSED" in codes
            else "unknown"
        )
        rows.append(
            CriterionEvaluation(
                criterion=F.LOCATION_AREA,
                result=result,
                severity=location.strength.value,
                importance=location.importance,
                evidence_ref=f"observation:{listing.observation_id}:address",
                fact_revision=str(listing.observation_id),
                reason_code="RESIDENTIAL_AREA_" + result.upper(),
                freshness="current" if result != "unknown" else "unknown",
            )
        )
    covered = {row.criterion for row in rows}
    from api.domain.rental_amenity_requirements import assess_accepted_amenities
    amenity_assessments = assess_accepted_amenities(listing, state)
    amenity_fully_supported = bool(amenity_assessments) and not any(
        a.feature == 'unsupported_amenity_component' for a in amenity_assessments)
    if amenity_assessments:
        if amenity_fully_supported:
            rows = [row for row in rows if row.criterion != F.AMENITIES]
        pref = preferences[F.AMENITIES]
        for assessment in amenity_assessments:
            rows.append(CriterionEvaluation(criterion=F.AMENITIES,
                result='pass' if assessment.outcome == 'pass' else 'fail' if assessment.outcome == 'conflict' else 'unknown',
                severity=pref.strength.value, importance=pref.importance,
                evidence_ref=assessment.reference if assessment.quote else None,
                reason_code='ROOM_AMENITY_'+assessment.feature.upper()+'_'+assessment.outcome.upper(),
                fact_revision=str(listing.observation_id), freshness='current' if assessment.quote else 'unknown'))
        covered.add(F.AMENITIES)
    for pref in state.values:
        inactive = pref.field in ROOM_BOOLEAN_FIELDS and (
            pref.value is True
            if pref.field == F.LANDLORD_RESIDENT_ACCEPTED
            else pref.value is False
        )
        capacity_covered = pref.field == F.TWO_OCCUPANTS_REQUIRED and whole_unit_capacity_covers_two(state)
        alias_covered = pref.field == F.POLICY_COOKING and redundant_cooking_policy(state)
        if inactive or capacity_covered or alias_covered:
            rows.append(
                CriterionEvaluation(
                    criterion=pref.field,
                    result="not_applicable",
                    severity=pref.strength.value,
                    importance=pref.importance,
                    reason_code="COVERED_BY_CANONICAL_COOKING" if alias_covered else "COVERED_BY_WHOLE_UNIT_CAPACITY" if capacity_covered else "NO_ACTIVE_REQUIREMENT",
                    freshness="not_applicable",
                )
            )
        elif pref.field == F.RENTAL_MODE:
            scope = listing.advisor_evidence.source_scope.value if listing.advisor_evidence else "unknown"
            mode_result = (
                "not_applicable"
                if pref.value == "any"
                else "unknown"
                if listing.rental_mode is None or scope == "conflict"
                else "pass"
                if pref.value == listing.rental_mode
                else "fail"
            )
            rows.append(
                CriterionEvaluation(
                    criterion=pref.field,
                    result=mode_result,
                    severity=pref.strength.value,
                    importance=pref.importance,
                    reason_code="RENTAL_OBJECT_" + mode_result.upper(),
                    evidence_ref=f"observation:{listing.observation_id}:listing_type",
                    fact_revision=str(listing.observation_id),
                    freshness="unknown" if mode_result == "unknown" else "current",
                )
            )
        elif pref.field == F.MEDIA_REQUIRED:
            result = (
                "not_applicable"
                if pref.value is False
                else "pass"
                if listing.media
                else "unknown"
            )
            rows.append(
                CriterionEvaluation(
                    criterion=pref.field,
                    result=result,
                    severity=pref.strength.value,
                    importance=pref.importance,
                    reason_code="MEDIA_" + result.upper(),
                    evidence_ref=f"observation:{listing.observation_id}:media",
                    fact_revision=str(listing.observation_id),
                    freshness="unknown" if result == "unknown" else "current",
                )
            )
        elif (
            pref.field not in covered
            and pref.field not in CONTEXT_FIELDS
            and pref.field != F.LOCATION_AREA
        ):
            rows.append(
                CriterionEvaluation(
                    criterion=pref.field,
                    result="unknown",
                    severity=pref.strength.value,
                    importance=pref.importance,
                    reason_code="SCREENING_EVIDENCE_MISSING",
                    freshness="unknown",
                )
            )
        if pref.field in CONTEXT_FIELDS:
            rows.append(
                CriterionEvaluation(
                    criterion=pref.field,
                    result="not_applicable",
                    severity=pref.strength.value,
                    importance=pref.importance,
                    reason_code="INTENT_CONTEXT_NOT_LISTING_PROOF",
                    freshness="not_applicable",
                )
            )
    hard_failed = any(
        d.status == D.HARD_FAIL for d in screening.decisions
        if not (amenity_fully_supported and preference_field(d.criterion_id) == F.AMENITIES)
    ) or any(r.result == "fail" and r.severity == "hard" for r in rows)
    unknown = any(
        d.status in {D.UNKNOWN, D.UNSUPPORTED} for d in screening.decisions
        if not (amenity_fully_supported and preference_field(d.criterion_id) == F.AMENITIES)
    ) or any(r.result == "unknown" for r in rows)
    soft_missed = any(
        d.status == D.SOFT_MISS for d in screening.decisions
    ) or any(r.result == "fail" for r in rows)
    group = (
        "excluded"
        if hard_failed
        else "needs_verification"
        if unknown or not rows
        else "soft_tradeoff"
        if soft_missed
        else "verified"
    )
    return CandidateEvaluation(
        listing_id=listing.listing_id,
        preference_revision=state.revision,
        catalog_revision=catalog_revision,
        group=group,
        criteria=tuple(rows),
    )


def soft_compromise_key(evaluation: CandidateEvaluation) -> tuple[int, int, int]:
    """Lexicographic losses: sacrifice nice-to-have before important/primary.

    Unknowns never count as misses and hard failures never enter this tier.
    Count a canonical field once even when several derived rules describe it.
    """
    if evaluation is None:
        return (0, 0, 0)
    misses = {c.criterion: c.importance.value for c in evaluation.criteria
        if c.severity == "soft" and c.result == "fail"}
    return tuple(sum(v == importance for v in misses.values())
        for importance in ("primary", "important", "nice_to_have"))


def ordinal_utility(evaluation: CandidateEvaluation) -> int:
    # One reward per canonical preference, not per duplicate/derived rule.
    by_field = {}
    for criterion in evaluation.criteria:
        by_field.setdefault(criterion.criterion, []).append(criterion)
    return sum(
        WEIGHTS[items[0].importance.value]
        for items in by_field.values()
        if all(c.result == "pass" for c in items)
    )


class RankingComponent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    field: F
    weight: int = Field(ge=1, le=3)
    quality: int = Field(ge=0, le=3)
    reason_code: Literal["EXPLICIT_PRICE_PRIORITY"]
    evidence_ref: str
    preference_evidence_ref: str
    importance_evidence_ref: str | None = None

    @property
    def utility(self) -> int:
        # Quality3 is the full ordinal reward; price never outweighs a same-
        # importance fully met Boolean criterion just because it has bands.
        return self.weight * self.quality // 3


def explicit_price_component(
    state: PreferenceState, listing: SearchListing, peers: Sequence[SearchListing]
) -> RankingComponent | None:
    priority = next(
        (v for v in state.values if v.field == F.PRIORITY and v.value == "price"), None
    )
    if priority is None or not re.search(
        r"优先|最重要|首要|priorit|most important",
        priority.evidence_text,
        re.IGNORECASE,
    ):
        return None
    from api.domain.rental_decision import qualified_price_for
    amount = lambda row: qualified_price_for(row, state=state)
    current = amount(listing)
    if current is None:
        return None
    prices = sorted({price.amount for row in peers if (price := amount(row)) is not None})
    quality = 2 if len(prices) == 1 else 3 if current.amount == prices[0] else 1 if current.amount == prices[-1] else 2
    budget = next(
        (
            v
            for v in state.values
            if v.field == F.BUDGET_MAX_MONTHLY_SGD and v.importance_source_message_id
        ),
        None,
    )
    return RankingComponent(
        field=F.PRIORITY,
        weight=WEIGHTS[budget.importance.value] if budget else 3,
        quality=quality,
        reason_code="EXPLICIT_PRICE_PRIORITY",
        evidence_ref=f"observation:{listing.observation_id}:monthly_rent_sgd",
        preference_evidence_ref=f"turn:{priority.source_message_id}:priority",
        importance_evidence_ref=f"turn:{budget.importance_source_message_id}:budget.importance"
        if budget
        else None,
    )


def proximity_tier(listing):
    codes = {r.code for r in getattr(listing, "match_reasons", ())}
    if codes & {"DESTINATION_PRECISE_NEARBY", "DESTINATION_REFERENCE_NEARBY"}:
        return 0
    if codes & {"DESTINATION_COARSE_HINT", "DESTINATION_REFERENCE_REACHABLE"}:
        return 1
    return 2


def prioritize_proximity(state):
    destinations = [v for v in state.values if v.field in {F.DESTINATION_FREQUENT, F.DESTINATION_SCHOOL, F.DESTINATION_WORKPLACE}]
    if not destinations:
        return False
    strongest = max(WEIGHTS[v.importance.value] for v in destinations)
    other_priority = next((v for v in state.values if v.field==F.PRIORITY and v.value in {"price", "comfort"}), None)
    return not other_priority or strongest > WEIGHTS[other_priority.importance.value]


def rank_search_result(
    state: PreferenceState, result: ListingSearchResult, *, check_work=None,
) -> ListingSearchResult:
    """Eligibility groups precede utility; immutable input and stable ties."""
    from api.domain.search import CandidateEligibility

    check = check_work or (lambda: None)
    check()
    catalog = result.projection.catalog_revision if result.projection else "unavailable"
    ranked = []
    for listing in result.listings:
        check()
        evaluation = evaluate_screened_candidate(
            state, listing, catalog_revision=catalog
        )
        if evaluation.group == "excluded":
            continue
        group = {
            "verified": "primary",
            "soft_tradeoff": "alternative",
            "needs_verification": "pending",
        }[evaluation.group]
        utility = ordinal_utility(evaluation)
        listing = listing.model_copy(
            update={
                "advisor_evaluation": evaluation,
                "ranking_policy_version": RANKING_VERSION,
                "deterministic_score": Decimal(utility),
                "score_version": SCORE_VERSION,
                "advisor_group": group,
                "eligibility": CandidateEligibility.NEEDS_CONFIRMATION
                if group == "pending"
                else CandidateEligibility.ELIGIBLE,
            }
        )
        timestamp = listing.fact_observed_at or datetime.min.replace(tzinfo=UTC)
        ranked.append(
            (
                {"primary": 0, "alternative": 1, "pending": 2}[group],
                not any(r.code in {"DESTINATION_COARSE_HINT", "DESTINATION_PRECISE_NEARBY", "DESTINATION_REFERENCE_NEARBY", "DESTINATION_REFERENCE_REACHABLE"} for r in listing.match_reasons),
                -utility,
                -timestamp.timestamp(),
                str(listing.listing_id),
                listing,
            )
        )
    priced = []
    economy = any(v.field == F.PRIORITY and v.value == "price" for v in state.values)
    for item in ranked:
        check()
        listing = item[-1]
        peers = [entry[-1] for entry in ranked if entry[0] == item[0]]
        component = explicit_price_component(state, listing, peers)
        if component is not None:
            utility = int(listing.deterministic_score) + component.utility
            listing = listing.model_copy(
                update={
                    "deterministic_score": Decimal(utility),
                    "ranking_components": (component,),
                }
            )
            item = (item[0], item[1], -utility, *item[3:-1], listing)
        # Preserve eligibility/locality and user utility before default comfort.
        # Proximity to the budget ceiling is never a quality reward.
        item = (*item[:3], value_key(listing, economy=economy, state=state), *item[3:])
        priced.append(item)
    def demand_key(row):
        check()
        listing = row[-1]
        compromise = soft_compromise_key(listing.advisor_evaluation)
        interest = listing.listing_id not in state.consultation.listing_feedback.liked_listing_ids
        from api.domain.budget_value import listing_value_loss, target_budget
        if target_budget(state) is not None:
            from api.domain.rental_decision import qualified_price_for
            loss = listing_value_loss(listing, state)
            price = qualified_price_for(listing, state=state) if economy else None
            # Soft price misses remain disclosed, but do not force an inferior
            # room ahead of a supported upgrade. Unverified evidence stays last.
            return (row[0] == 2, loss is None,
                price.amount if price is not None else Decimal(0),
                loss if loss is not None else Decimal(0),
                proximity_tier(listing) if prioritize_proximity(state) else 0,
                interest, *row[3:-1])
        if prioritize_proximity(state):
            # No hard conflict survives evaluation. This is exploration among
            # compatible/pending leads, not promotion of unknown prices/facts.
            period_conflict = bool(listing.advisor_evidence and listing.advisor_evidence.monthly_status == "conflict")
            return (row[0], period_conflict, compromise, proximity_tier(listing), row[2], interest, *row[3:-1])
        # Explicit economy/comfort priority wins over a default locality hint;
        # accepted hard evidence groups and utility are still preserved.
        return (row[0], compromise, row[2], row[1], interest, row[3], *row[4:-1])
    ordered = tuple(item[-1] for item in sorted(priced, key=demand_key))
    check()
    return result.model_copy(
        update={
            "listings": ordered,
            "eligible_total": sum(r.advisor_group != "pending" for r in ordered),
            "needs_confirmation_total": sum(
                r.advisor_group == "pending" for r in ordered
            ),
        }
    )


def conflicting_primary_goals(
    state: PreferenceState, result: ListingSearchResult
) -> tuple[F, F] | None:
    """Only explicit, unresolved soft priorities with observed opposing winners."""
    if any(v.field == F.PRIORITY for v in state.values) or any(
        a.field == F.PRIORITY for a in state.consultation.acknowledgements
    ):
        return None
    goals = [
        v.field
        for v in state.values
        if v.strength.value == "soft"
        and v.importance.value == "primary"
        and v.importance_evidence_text
    ]
    for index, left in enumerate(goals):
        for right in goals[index + 1 :]:
            supporters = {field: set() for field in (left, right)}
            for row in result.listings:
                evaluation = row.advisor_evaluation
                if evaluation is None or evaluation.group not in {
                    "verified",
                    "soft_tradeoff",
                }:
                    continue
                for criterion in evaluation.criteria:
                    if criterion.criterion in supporters and criterion.result == "pass":
                        supporters[criterion.criterion].add(row.listing_id)
            if (
                supporters[left]
                and supporters[right]
                and not supporters[left] & supporters[right]
            ):
                return left, right
    return None

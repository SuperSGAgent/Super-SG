"""Conservative criterion matrix. No scoring, SQL or provider execution."""

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field

from api.domain.advisor_facts import FactModel, PreferenceFact
from api.domain.preferences import COOKING_ALLOWED_ALIASES, PreferenceImportance
from api.domain.preferences import PreferenceField as F


class ListingFactEvidence(FactModel):
    value: Any = None
    status: Literal["present", "missing", "ambiguous", "invalid"]
    reference: str = Field(min_length=1)
    revision: str = Field(min_length=1)
    observed_at: AwareDatetime | None = None
    expires_at: AwareDatetime | None = None


class CriterionEvaluation(FactModel):
    criterion: F
    result: Literal["pass", "fail", "unknown", "not_applicable"]
    severity: Literal["hard", "soft", "flexible"] | None
    importance: PreferenceImportance
    evidence_ref: str | None = None
    reason_code: str
    fact_revision: str | None = None
    freshness: Literal["current", "stale", "unknown", "not_applicable"]
    supporting_evidence: tuple[ListingFactEvidence, ...] = ()


class CandidateEvaluation(FactModel):
    listing_id: UUID
    preference_revision: int = Field(ge=0)
    catalog_revision: str = Field(min_length=1)
    policy_version: Literal["advisor-evaluation-v1"] = "advisor-evaluation-v1"
    group: Literal["verified", "soft_tradeoff", "needs_verification", "excluded"]
    criteria: tuple[CriterionEvaluation, ...]
    # Calculation data is not current-party qualification authority.
    comparison_scope: Literal["source_filter", "current_party", "legacy_unqualified"] = "legacy_unqualified"


FIELD_MAP = {
    F.BUDGET_MAX_MONTHLY_SGD: "monthly_rent_sgd",
    F.BUDGET_TARGET_MONTHLY_SGD: "monthly_rent_sgd",
    F.TWO_OCCUPANT_BUDGET: "two_occupant_rent_sgd",
    F.HOUSEHOLD_OCCUPANTS: "max_occupants",
    F.BEDROOMS_MINIMUM: "bedrooms",
    F.BEDROOMS_PREFERRED: "bedrooms",
    F.LANDLORD_RESIDENT_ACCEPTED: "landlord_resident",
    F.PRIVATE_BATHROOM_REQUIRED: "private_bathroom",
    F.COOKING_REQUIRED: "cooking_allowed",
    F.UTILITIES_INCLUDED_REQUIRED: "utilities_included",
    F.TWO_OCCUPANTS_REQUIRED: "two_occupants_allowed",
}
REQUIREMENT_BOOLEANS = {
    F.PRIVATE_BATHROOM_REQUIRED,
    F.COOKING_REQUIRED,
    F.UTILITIES_INCLUDED_REQUIRED,
    F.TWO_OCCUPANTS_REQUIRED,
}
CONTEXT_FIELDS = {
    F.DESTINATION_FREQUENT,
    F.COMMUTE_FREQUENCY,
    F.HOUSEHOLD_PETS,
    F.PRIORITY,
    F.COMMUTE_MODE,
    F.COMMUTE_TIME_SEMANTICS,
    F.COMMUTE_TIME_WINDOW,
    F.COMMUTE_RECURRING_SCHEDULE,
}


def _usable(evidence: ListingFactEvidence | None, as_of: datetime) -> bool:
    return bool(
        evidence
        and evidence.status == "present"
        and evidence.value is not None
        and evidence.observed_at is not None
        and evidence.observed_at <= as_of
        and (evidence.expires_at is None or evidence.expires_at > as_of)
    )


def _compare(field: F, desired: Any, actual: Any) -> bool | None:
    if field in REQUIREMENT_BOOLEANS or field == F.LANDLORD_RESIDENT_ACCEPTED:
        if type(actual) is not bool:
            return None
        return actual is (field != F.LANDLORD_RESIDENT_ACCEPTED)
    if field in {
        F.BUDGET_MAX_MONTHLY_SGD,
        F.BUDGET_TARGET_MONTHLY_SGD,
        F.TWO_OCCUPANT_BUDGET,
        F.HOUSEHOLD_OCCUPANTS,
        F.BEDROOMS_MINIMUM,
        F.BEDROOMS_PREFERRED,
        F.COMMUTE_MAX_MINUTES,
    }:
        if isinstance(actual, bool):
            return None
        try:
            a, b = Decimal(str(actual)), Decimal(str(desired))
            if not a.is_finite() or a < 0:
                return None
            return (
                a <= b
                if field in {F.BUDGET_MAX_MONTHLY_SGD, F.BUDGET_TARGET_MONTHLY_SGD, F.TWO_OCCUPANT_BUDGET, F.COMMUTE_MAX_MINUTES}
                else a >= b
            )
        except (InvalidOperation, ValueError):
            return None
    # Callers must supply resolved canonical values, never fuzzy listing prose.
    return actual == desired


def calculate_fact_matrix(
    *,
    listing_id: UUID,
    preferences: tuple[PreferenceFact, ...],
    facts: dict[str, ListingFactEvidence],
    catalog_revision: str,
    as_of: datetime,
    listing_type: Literal["shared", "whole_unit"] = "shared",
) -> CandidateEvaluation:
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("evaluation requires an aware as_of")
    revisions = {p.task_revision for p in preferences}
    if len(revisions) != 1:
        raise ValueError("all preferences must belong to one revision")
    rows = []
    for pref in preferences:
        two_person_requirement = (
            pref.field == F.HOUSEHOLD_OCCUPANTS
            and type(pref.value) is int
            and pref.value >= 2
            and pref.status == "confirmed"
            and pref.strength != "flexible"
            and listing_type == "shared"
        )
        legacy_cook = pref.field == F.POLICY_COOKING and str(pref.value).strip().casefold() in COOKING_ALLOWED_ALIASES
        whole_two = listing_type == "whole_unit" and pref.field == F.TWO_OCCUPANTS_REQUIRED
        capacity_covered = whole_two and any(p.field==F.HOUSEHOLD_OCCUPANTS and p.status=="confirmed" and p.strength=="hard" and p.value>=2 for p in preferences)
        evidence = facts.get("cooking_allowed" if legacy_cook else "max_occupants" if whole_two else FIELD_MAP.get(pref.field, pref.field.value))
        supporting = [evidence] if evidence else []
        reason, result, freshness = "EVIDENCE_UNKNOWN", "unknown", "unknown"
        if pref.status in {"unknown", "declined"} and pref.value is None:
            continue
        disabled = (
            capacity_covered or pref.strength == "flexible"
            or pref.field in CONTEXT_FIELDS
            or (pref.field in REQUIREMENT_BOOLEANS and pref.value is False)
            or (pref.field == F.LANDLORD_RESIDENT_ACCEPTED and pref.value is True)
        )
        if disabled:
            reason, result, freshness = (
                "NO_ACTIVE_REQUIREMENT",
                "not_applicable",
                "not_applicable",
            )
        elif pref.status != "confirmed":
            reason = "PREFERENCE_AMBIGUOUS"
        elif _usable(evidence, as_of):
            matched = _compare(F.COOKING_REQUIRED if legacy_cook else F.HOUSEHOLD_OCCUPANTS if whole_two else pref.field, True if legacy_cook else 2 if whole_two else pref.value, evidence.value)
            if matched is not None:
                reason = "CRITERION_MET" if matched else "CRITERION_NOT_MET"
                result, freshness = ("pass" if matched else "fail"), "current"
                if matched and two_person_requirement:
                    policy = facts.get("two_occupants_allowed")
                    if policy:
                        supporting.append(policy)
                    if not _usable(policy, as_of) or type(policy.value) is not bool:
                        result, reason, freshness = (
                            "unknown",
                            "TWO_PERSON_POLICY_UNKNOWN",
                            "unknown",
                        )
                    elif not policy.value:
                        result, reason = "fail", "TWO_PERSON_POLICY_REFUSED"
                    if policy:
                        evidence = policy
        elif (
            evidence
            and evidence.expires_at is not None
            and evidence.expires_at <= as_of
        ):
            reason, freshness = "EVIDENCE_STALE", "stale"
        if two_person_requirement:
            policy = facts.get("two_occupants_allowed")
            if _usable(policy, as_of) and policy.value is False:
                result, reason, freshness = (
                    "fail",
                    "TWO_PERSON_POLICY_REFUSED",
                    "current",
                )
                evidence = policy
                if policy not in supporting:
                    supporting.append(policy)
        rows.append(
            CriterionEvaluation(
                criterion=pref.field,
                result=result,
                severity=pref.strength,
                importance=pref.importance,
                evidence_ref=evidence.reference if evidence else None,
                reason_code=reason,
                fact_revision=evidence.revision if evidence else None,
                freshness=freshness,
                supporting_evidence=tuple(supporting),
            )
        )
    group = (
        "excluded"
        if any(r.severity == "hard" and r.result == "fail" for r in rows)
        else "needs_verification"
        if not rows or any(r.result == "unknown" for r in rows)
        else "soft_tradeoff"
        if any(r.result == "fail" for r in rows)
        else "verified"
    )
    return CandidateEvaluation(
        listing_id=listing_id,
        preference_revision=next(iter(revisions)),
        catalog_revision=catalog_revision,
        group=group,
        criteria=tuple(rows),
        comparison_scope="source_filter",
    )


def evaluate_candidate(*, listing_id: UUID, preferences: tuple[PreferenceFact, ...],
    facts: dict[str, ListingFactEvidence], catalog_revision: str, as_of: datetime,
    listing_type: Literal["shared", "whole_unit"] = "shared", candidate_assessment=None,
) -> CandidateEvaluation:
    """Low-level facts are unqualified; current service consumers pass producer output."""
    if candidate_assessment is None:
        return calculate_fact_matrix(listing_id=listing_id, preferences=preferences, facts=facts,
            catalog_revision=catalog_revision, as_of=as_of, listing_type=listing_type)
    from api.domain.advisor_facts import preference_facts
    from api.domain.rental_decision import ASSESSMENT_POLICY_VERSION
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("evaluation requires an aware as_of")
    context = getattr(candidate_assessment, "assessment_context", None)
    result = getattr(candidate_assessment, "candidate_evaluation", None)
    if (context is None or result is None
            or candidate_assessment.assessment_policy_version != ASSESSMENT_POLICY_VERSION
            or str(candidate_assessment.listing_id) != str(listing_id)
            or context.catalog_revision != catalog_revision
            or tuple(preferences) != preference_facts(context.state)):
        raise ValueError("CURRENT_CANDIDATE_ASSESSMENT_REQUIRED")
    return result

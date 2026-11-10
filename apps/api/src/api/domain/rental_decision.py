"""Rental-only, source-bound decision evidence; not a new matcher or fact store.

Unknown/conflicting reports remain unknown. This record is shared by route
admission, exploration and model cards, rather than reinterpreted at each stage.
"""
import hashlib
import json
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from api.domain.candidate_evaluation import CandidateEvaluation
from api.domain.normalization import FieldStatus
from api.domain.preferences import PreferenceState
from api.domain.rental_candidate_evidence import (
    CandidateEvidence,
    SourceTagEvidence,
    months,
)
from api.domain.rental_eligibility_answers import EligibilityAnswer
from api.domain.rental_price_evidence import SourceMonthlyPriceProof
from api.domain.screening import (
    CriterionDecision,
    CriterionKind,
    CriterionType,
    HardOutcome,
    ListingSnapshot,
    ReasonCode,
    ScreeningCriterion,
    ScreeningEvidence,
    ScreeningResult,
    ScreenListingRequest,
    SoftSummary,
    evaluate_listing_screening,
)
from api.domain.screening import DecisionStatus as D

ASSESSMENT_POLICY_VERSION = "rental-candidate-assessment-v4"
# Serialized v4 remains readable, but an older producer's verdict is not a
# current proof after its semantic guards change. Commit this producer epoch
# into both per-candidate and persisted recommendation identities. Never
# re-stamp historical objects or silently upgrade them on display.
ASSESSMENT_SEMANTIC_REVISION = "source-offer-object-20261110-r18"

# Closed nominal modifiers of a literally stated person attribute. Consuming
# one never establishes nationality, ethnicity, gender or any other attribute
# by inference; the attribute noun must itself be present in the same clause.
_PERSON_ORIGIN_ADJECTIVE = r'(?:马来西亚|新加坡|中国|印度|菲律宾|越南|泰国|缅甸|印度尼西亚|印尼)(?:籍)?'
_PERSON_ORIGIN_ADJECTIVE_EN = r'(?:Malaysian|Singaporean|Chinese|Indian|Filipino|Vietnamese|Thai|Burmese|Indonesian)'


def _identity(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _assessment_identity(source_identity, context_identity):
    return _identity([ASSESSMENT_POLICY_VERSION, ASSESSMENT_SEMANTIC_REVISION,
        source_identity, context_identity])


class CanonicalOwnerMonthlySource(BaseModel):
    """Structured owner publication, not an inferred portal-price permission."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    listing_id: str
    observation_id: str
    publication_receipt_id: str
    owner_identity_sha256: str
    amount: Decimal = Field(gt=0)
    currency: Literal["SGD"] = "SGD"
    period: Literal["month"] = "month"
    source_provenance: Literal["user_provided"] = "user_provided"
    rule_id: Literal["monthly_rent_sgd.explicit_sgd_monthly.v1"] = "monthly_rent_sgd.explicit_sgd_monthly.v1"
    field: Literal["normalization_metadata.fields.monthly_rent_sgd"] = "normalization_metadata.fields.monthly_rent_sgd"
    room: None = None
    occupants: None = None
    authority: Literal["owner_structured_advertisement_not_final_rent"] = "owner_structured_advertisement_not_final_rent"


class ValidatedRouteEvidence(BaseModel):
    """Server-derived after the existing route caller's ownership/scenario fence.

    Never reconstructed from a ScreeningCriterion rule_id/reference string.
    Missing expiry on old pure callers is retained as calculation data, not a
    reusable route cache permission; production route caches always carry it.
    """
    model_config = ConfigDict(extra="forbid", frozen=True)
    route_id: str
    listing_id: str
    observation_id: str
    preference_identity: str
    owner_id: str | None = None
    task_id: str | None = None
    catalog_revision: str | None = None
    scenario_identity_sha256: str | None = Field(default=None, min_length=64, max_length=64)
    total_seconds: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    status: Literal["available", "unavailable"]
    basis: Literal["explicit", "estimate", "assumed_reference"]
    option_count: int = Field(default=1, ge=0)
    statistic: Literal["observed_duration", "median"] = "observed_duration"
    observed_at: AwareDatetime
    expires_at: AwareDatetime | None = None

    def applies(self, raw, context, now):
        from api.domain.preference_identity import state_identity
        return (self.listing_id == raw.listing_id and self.observation_id == raw.observation_id
            and self.preference_identity == state_identity(context.state)
            and self.observed_at <= now
            and (self.expires_at > now if self.expires_at is not None else
                context.owner_id is None and context.task_id is None and self.owner_id is None and self.task_id is None)
            and self.owner_id == context.owner_id and self.task_id == context.task_id
            and self.catalog_revision == context.catalog_revision
            and (context.owner_id is None and context.task_id is None or
                self.expires_at is not None and self.scenario_identity_sha256 is not None))


class CandidateAssessmentContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    state: PreferenceState
    reports: tuple[str, ...] = ()
    context_quotes: tuple[str, ...] = ()
    eligibility_answers: tuple[EligibilityAnswer, ...] = ()
    catalog_revision: str | None = None
    owner_id: str | None = None
    task_id: str | None = None
    context_epoch: str | None = None
    scope: Literal["personal", "source_browse"] = "personal"
    criteria: tuple[ScreeningCriterion, ...] = ()
    requested_rental_mode: Literal["shared", "whole_unit"] | None = None
    residential_area_match: Literal["pass", "fail", "unknown"] = "unknown"
    media_present: bool | None = None

    @field_validator("state")
    @classmethod
    def canonical_accepted_state(cls, value):
        # The same accepted typed state must have one identity before/after a
        # real JSON/DB round trip (e.g. validated numeric budget2200.0).
        return PreferenceState.model_validate(value.model_dump(mode="json"))

    @property
    def identity(self):
        return _identity(self.model_dump(mode="json"))


class QualifiedMonthlyPrice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    amount: Decimal
    currency: Literal["SGD"] = "SGD"
    period: Literal["month"] = "month"
    occupants: int | None
    room: str | None
    basis: Literal["source_party_monthly", "unmarked_single_room_monthly", "whole_unit_monthly"]
    proofs: tuple[SourceMonthlyPriceProof | CanonicalOwnerMonthlySource, ...]
    authority: Literal["current_context_source_comparison"] = "current_context_source_comparison"


class AdvertisedPriceField(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    field: Literal["monthly_rent_sgd", "two_occupant_rent_sgd"]
    amount: Decimal
    status: str
    reference: str
    authority: Literal["normalized_advertisement_not_party_price"] = "normalized_advertisement_not_party_price"


class NormalizedSourcePrice(BaseModel):
    """Lossless server input, including absence; never a comparable offer."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    field: Literal["monthly_rent_sgd", "two_occupant_rent_sgd"]
    amount: Decimal | None
    status: str | None
    reference: str


class LegacyScreeningUnknown(BaseModel):
    """Incomplete old screening can preserve a gap, never grant a pass."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: Literal["HARD"] = "HARD"
    status: Literal["UNKNOWN", "UNSUPPORTED"]
    field: str
    type: str = ""


class CandidateAssessmentInput(BaseModel):
    """Lossless source/normalized data, never a previously qualified price."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    listing_id: str
    observation_id: str
    title: str | None = None
    description: str | None = None
    listing_type: str = "room"
    monthly_rent_sgd: Decimal | None = None
    two_occupant_rent_sgd: Decimal | None = None
    two_occupants_allowed: bool | None = None
    max_occupants: int | None = None
    cooking_allowed: bool | None = None
    landlord_resident: bool | None = None
    private_bathroom: bool | None = None
    utilities_included: bool | None = None
    bedrooms: int | None = None
    bathrooms: Decimal | None = None
    floor_area_sqft: Decimal | None = None
    furnished_status: str | None = None
    availability_date: date | None = None
    property_type: str | None = None
    advisor_evidence: CandidateEvidence | None = None
    canonical_owner_monthly_source: CanonicalOwnerMonthlySource | None = None
    validated_route_evidence: ValidatedRouteEvidence | None = None
    advertised_price_fields: tuple[AdvertisedPriceField, ...] = ()
    field_statuses: dict[str, Any] = Field(default_factory=dict)
    screening: ScreeningResult | None = None
    legacy_screening_unknowns: tuple[LegacyScreeningUnknown, ...] = ()
    hard_failure_reasons: tuple[str, ...] = ()

    @property
    def source_identity(self):
        value = self.model_dump(mode="json", exclude={"screening", "legacy_screening_unknowns", "hard_failure_reasons", "field_statuses"})
        facts = self.advisor_evidence
        if facts is not None:
            value["private_source_evidence"] = {
                "offer_object": facts.offer_object.model_dump(mode="json"),
                "privacy_conflict": facts.privacy_conflict, "multiple_addresses": facts.multiple_addresses,
                "source_tags": [t.model_dump(mode="json") for t in facts.source_tags],
                "source_scope": facts.source_scope.model_dump(mode="json"),
                "advertised_offers": [o.model_dump(mode="json") for o in facts.advertised_offers]}
        return _identity(value)


def assessment_input(row):
    if isinstance(row, CandidateAssessmentInput):
        return _canonical_source_input(row)
    values = {name: getattr(row, name) for name in CandidateAssessmentInput.model_fields
              if hasattr(row, name) and name not in {"listing_id", "observation_id", "screening", "hard_failure_reasons"}}
    if getattr(row, "observation_id", None) is None:
        raise ValueError("SOURCE_OBSERVATION_REQUIRED")
    values.update(listing_id=str(row.listing_id), observation_id=str(row.observation_id))
    values["listing_type"] = getattr(row, "listing_type", None) or (
        "whole_unit" if getattr(row, "rental_mode", None) == "whole_unit" else "room")
    screening = getattr(row, "screening", None)
    if screening is not None:
        if hasattr(screening, "model_dump"):
            values["screening"] = ScreeningResult.model_validate(screening.model_dump())
        else:
            # Old in-process consumers supplied partial records, not executable
            # criteria. Preserve only their negative/unknown observation; do not
            # fabricate a target or revive a legacy positive qualification.
            values["legacy_screening_unknowns"] = tuple(LegacyScreeningUnknown(
                status=str(d.status), field=str(getattr(getattr(d, "evidence", None), "field", "screening")),
                type=str(getattr(d, "type", ""))) for d in getattr(screening, "decisions", ())
                if str(getattr(d, "kind", "")) == "HARD" and str(getattr(d, "status", "")) in {"UNKNOWN", "UNSUPPORTED"})
    values["hard_failure_reasons"] = tuple(str(getattr(r, "code", r)) for r in getattr(row, "hard_failure_reasons", ()))
    # A row's convenience amount may already be a compatibility projection.
    # The separately retained normalized source amount remains the raw input.
    # Search display fields describe party-comparability, not raw source
    # normalization. Reconstruct both price inputs from their separately
    # retained source amount AND status before canonicalization. Otherwise a
    # truthful unknown display price changes the source fingerprint on reload.
    source_prices = getattr(row, "normalized_source_prices", ())
    if source_prices and (len(source_prices) != 2 or {item.field for item in source_prices}
            != {"monthly_rent_sgd", "two_occupant_rent_sgd"}
            or any(item.reference != f"observation:{row.observation_id}:{item.field}" for item in source_prices)):
        raise ValueError("SOURCE_PRICE_INPUT_NOT_BOUND")
    recorded = source_prices or values.get("advertised_price_fields", ())
    if recorded:
        statuses = dict(values.get("field_statuses", {}))
        for field in recorded:
            values[field.field] = field.amount
            statuses[field.field] = field.status
        values["field_statuses"] = statuses
    return _canonical_source_input(CandidateAssessmentInput(**values))


def _canonical_source_input(raw):
    # Source-only projection must be identical before search and on its typed
    # row afterwards; it cannot assign personal price or maximum capacity.
    snapshot = source_snapshot(raw)
    updates = {name: snapshot.evidence[name].normalized_value
        for name in ("max_occupants", "two_occupants_allowed", "monthly_rent_sgd", "two_occupant_rent_sgd")}
    for name in ("monthly_rent_sgd", "two_occupant_rent_sgd"):
        status = raw.field_statuses.get(name)
        status = status.get("status") if isinstance(status, dict) else status
        if status == FieldStatus.PRESENT and getattr(raw, name) is None:
            updates[name] = None  # incoherent PRESENT legacy record is not a source proof
    # Canonicalization is repeated at legacy/service boundaries. Retain
    # ambiguity instead of turning its cleared amount into a new missing field
    # that could be filled from another room's offer on the second pass.
    statuses = dict(raw.field_statuses)
    for name in updates:
        old = statuses.get(name)
        statuses[name] = {**old, "status": snapshot.evidence[name].field_status.value} if isinstance(old, dict) else snapshot.evidence[name].field_status.value
    updates["field_statuses"] = statuses
    return raw.model_copy(update=updates)


class RestrictionEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    condition: Literal["cooking", "roommate_occupant", "screening"]
    outcome: Literal["conflict", "unknown"]
    field: str
    quote: str
    span: tuple[int, int] | None = None
    reference: str


class RentalOfferEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    offer_id: str
    occupants: int | None
    monthly_total: Decimal | None
    quote: str
    source_spans: tuple[tuple[int, int], ...]
    period_basis: str
    period_context: str | None = None
    accommodation_scope: Literal["single_room_advertisement", "unresolved_within_advertisement"]


class RentalCondition(BaseModel):
    """Source-scoped eligibility, not a user requirement inferred from an ad."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    topic: str
    outcome: Literal["pass", "conflict", "needs_user", "needs_source"]
    field: str
    quote: str
    reference: str
    span: tuple[int, int] | None = None
    required_value: str | None = None
    user_field: str | None = None
    # A non-blocking restriction is not proof that an active preference fits.
    result_basis: Literal["eligibility_clearance", "source_predicate_match", "source_predicate_mismatch"] = "eligibility_clearance"


class RentalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    listing_id: str
    observation_id: str
    automatic_route: Literal["eligible_for_measurement", "excluded_known_conflict"]
    restrictions: tuple[RestrictionEvidence, ...] = ()
    advertised_fields: tuple[AdvertisedPriceField, ...] = ()
    comparable_monthly_total: Decimal | None = None
    price_status: Literal["comparable", "conflict", "party_or_period_unknown"]
    offers: tuple[RentalOfferEvidence, ...] = ()
    source_tags: tuple[SourceTagEvidence, ...] = ()
    source_tag_authority: Literal["advertisement_not_current_confirmation"] = "advertisement_not_current_confirmation"
    price_issues: tuple[str, ...] = ()
    unknown_is_not_match: bool = True
    eligibility: Literal["eligible", "needs_clarification", "excluded"] = "needs_clarification"
    conditions: tuple[RentalCondition, ...] = ()
    assessment_policy_version: str | None = None
    assessment_identity: str | None = None
    source_identity: str | None = None
    assessment_context_identity: str | None = None
    preference_identity: str | None = None
    raw_advertised_amounts: tuple[AdvertisedPriceField, ...] = ()
    qualified_monthly_price: QualifiedMonthlyPrice | None = None
    assessment_context: CandidateAssessmentContext | None = Field(default=None, exclude=True)
    screening_result: ScreeningResult | None = Field(default=None, exclude=True)
    candidate_evaluation: CandidateEvaluation | None = Field(default=None, exclude=True)


def assess_candidate(raw: CandidateAssessmentInput, context: CandidateAssessmentContext) -> RentalDecision:
    from api.domain.preference_identity import state_identity
    raw = assessment_input(raw)
    # Prior observation statuses are data, never a new user requirement.
    semantic_raw = raw.model_copy(update={
        "screening": raw.screening.model_copy(update={"decisions": tuple(d for d in raw.screening.decisions
            if _legacy_requirement_is_current(d, context.state, context.criteria))}) if raw.screening is not None else None,
        "legacy_screening_unknowns": tuple(d for d in raw.legacy_screening_unknowns
            if _legacy_requirement_is_current(d, context.state, context.criteria))})
    decision = _decision_from_input(semantic_raw, context.state, reports=context.reports,
        context_quotes=context.context_quotes, eligibility_answers=context.eligibility_answers,
        personal=context.scope == "personal")
    decision = decision.model_copy(update={
        "assessment_policy_version": ASSESSMENT_POLICY_VERSION,
        "source_identity": raw.source_identity,
        "assessment_context_identity": context.identity,
        "preference_identity": state_identity(context.state),
        "assessment_identity": _assessment_identity(raw.source_identity, context.identity),
        "assessment_context": context,
        "raw_advertised_amounts": raw.advertised_price_fields,
    })
    snapshot = source_snapshot(raw)
    criteria = source_filter_criteria(raw.listing_type, context.criteria) if context.scope == "source_browse" else context.criteria
    screening = evaluate_listing_screening(ScreenListingRequest(listing_id=raw.listing_id,
        observation_id=raw.observation_id, criteria=criteria, rule_set_version="m05-search-v1"),
        snapshot, candidate_assessment=decision,
        comparison_scope="current_party" if context.scope == "personal" else "source_filter")
    if raw.advisor_evidence is not None:
        screening = _source_screening(screening, raw.advisor_evidence, context.requested_rental_mode)
    screening = _two_person_policy(screening, snapshot, raw.listing_type, context.criteria)
    screening = _route_screening(screening, raw, context)
    screening = screening_for_assessment(screening, decision)
    conditions = list(decision.conditions)
    for item in screening.decisions:
        if item.kind != CriterionKind.HARD or item.status in {D.HARD_PASS, D.SOFT_MATCH}:
            continue
        field = item.evidence.field
        # Route measurements are downstream of advertisement admission. Keep
        # their UNKNOWN/UNSUPPORTED screening and ranking evidence intact, but
        # do not demand that the advertisement provide the user's commute.
        # A measured HARD_FAIL still excludes the candidate below.
        if (item.type == "commute.max_minutes" and item.status in {D.UNKNOWN, D.UNSUPPORTED}):
            continue
        if any(c.field == field and c.outcome in {"conflict", "needs_source", "needs_user"} for c in conditions):
            continue
        if field in {"monthly_rent_sgd", "two_occupant_rent_sgd"} and any(c.topic == "party_monthly_price" for c in conditions):
            continue
        conditions.append(RentalCondition(topic="required_source_evidence",
            outcome="conflict" if item.status == D.HARD_FAIL else "needs_source",
            field=field, quote="", reference=item.evidence.normalization_provenance_reference))
    eligibility = "excluded" if any(c.outcome == "conflict" for c in conditions) else "needs_clarification" if any(c.outcome in {"needs_source", "needs_user"} for c in conditions) else "eligible"
    decision = decision.model_copy(update={"screening_result": screening, "conditions": tuple(conditions),
        "eligibility": eligibility, "automatic_route": "excluded_known_conflict" if eligibility == "excluded" else "eligible_for_measurement"})
    # Qualification projection is executed only inside this producer. Ranking
    # and the comparison API receive this exact object, not competing matrices.
    from types import SimpleNamespace

    from api.domain.advisor_ranking import _project_assessment_evaluation
    view = SimpleNamespace(**raw.model_dump(exclude={"advisor_evidence", "screening"}))
    view.advisor_evidence = raw.advisor_evidence
    view.rental_mode = "shared" if raw.listing_type == "room" else "whole_unit"
    view.media = (True,) if context.media_present is True else ()
    view.match_reasons = tuple(SimpleNamespace(code=code) for code in
        (["LOCATION_MATCHED"] if context.residential_area_match == "pass" else
         ["SOFT_LOCATION_MISSED"] if context.residential_area_match == "fail" else []))
    evaluated = _project_assessment_evaluation(context.state, view, decision,
        catalog_revision=context.catalog_revision or "unbound")
    rows = []
    for row in evaluated.criteria:
        matched = [c for c in decision.conditions if c.user_field == row.criterion.value]
        if matched:
            outcome = ("fail" if any(c.outcome == "conflict" for c in matched)
                else "unknown" if any(c.outcome in {"needs_source", "needs_user"} for c in matched)
                else "fail" if any(c.result_basis == "source_predicate_mismatch" for c in matched)
                else "pass" if row.result != "fail" and any(c.result_basis == "source_predicate_match" for c in matched)
                else row.result)
            row = row.model_copy(update={"result": outcome, "freshness": "unknown" if outcome == "unknown" else "current",
                "reason_code": "SHARED_CANDIDATE_" + outcome.upper(), "evidence_ref": matched[0].reference})
        rows.append(row)
    hard_failures = [r for r in rows if r.severity == "hard" and r.result == "fail"]
    if hard_failures:
        extra = tuple(RentalCondition(topic="required_source_evidence", outcome="conflict",
            field=r.criterion.value, user_field=r.criterion.value, quote="",
            reference=r.evidence_ref or f"observation:{raw.observation_id}:{r.criterion.value}")
            for r in hard_failures if not any(c.user_field == r.criterion.value and c.outcome == "conflict" for c in decision.conditions))
        decision = decision.model_copy(update={"eligibility": "excluded", "automatic_route": "excluded_known_conflict",
            "conditions": (*decision.conditions, *extra)})
    group = "excluded" if decision.eligibility == "excluded" else "needs_verification" if decision.eligibility == "needs_clarification" or not rows or any(r.result == "unknown" for r in rows) else "soft_tradeoff" if any(r.result == "fail" for r in rows) else "verified"
    return decision.model_copy(update={"candidate_evaluation": evaluated.model_copy(update={"criteria": tuple(rows), "group": group,
        "comparison_scope": "current_party" if context.scope == "personal"
            and (raw.validated_route_evidence is None or
                raw.validated_route_evidence.expires_at is not None
                and context.owner_id is not None and context.task_id is not None)
            else "source_filter"})})


def source_snapshot(raw):
    """Source data only. Personal comparisons must go through assess_candidate."""
    evidence = {}
    fields = ("monthly_rent_sgd", "two_occupant_rent_sgd", "max_occupants", "two_occupants_allowed",
        "cooking_allowed", "landlord_resident", "private_bathroom", "utilities_included", "bedrooms",
        "bathrooms", "floor_area_sqft", "furnished_status", "availability_date", "property_type")
    for field in fields:
        value = getattr(raw, field)
        status = raw.field_statuses.get(field)
        status = status.get("status") if isinstance(status, dict) else status
        try:
            status = FieldStatus(status)
        except (ValueError, TypeError):
            status = FieldStatus.PRESENT if value is not None else FieldStatus.MISSING
        if status == FieldStatus.PRESENT and value is None:
            status = FieldStatus.MISSING  # incomplete legacy data is never positive
        evidence[field] = ScreeningEvidence(field=field, normalized_value=value if status == FieldStatus.PRESENT else None,
            field_status=status, normalization_provenance_reference=f"observation:{raw.observation_id}:{field}",
            authority="source_filter")
    snapshot = ListingSnapshot(listing_id=raw.listing_id, observation_id=raw.observation_id, evidence=evidence)
    return _source_snapshot(snapshot, raw.advisor_evidence, raw.listing_type) if raw.advisor_evidence is not None else snapshot


def source_filter_criteria(listing_type, criteria):
    """Lossless typed query adaptation, NOT personal qualification.

    Preserve criterion ID/target/kind and the exact pair price evidence field;
    do not relabel a room's base price as its pair amount. Whole-unit amounts
    are unaffected by the room-only pair-price rule.
    """
    if listing_type == "room" and any(c.type == CriterionType.MIN_MAX_OCCUPANTS and c.target == 2 for c in criteria):
        return tuple(c.model_copy(update={"type": "maximum_two_occupant_monthly_rent_sgd"})
            if c.type == CriterionType.MAX_MONTHLY_RENT_SGD else c for c in criteria)
    return criteria


def screening_for_assessment(screening, decision):
    """Lossless projection of canonical conditions, not another parser/matcher."""
    decisions = []
    for item in screening.decisions:
        conditions = [c for c in decision.conditions if c.field == item.evidence.field
            or c.user_field and item.criterion_id == "preference:" + c.user_field]
        if conditions:
            if any(c.outcome == "conflict" for c in conditions):
                status = D.HARD_FAIL if item.kind == CriterionKind.HARD else D.SOFT_MISS
            elif any(c.outcome in {"needs_source", "needs_user"} for c in conditions):
                status = D.UNKNOWN
            elif any(c.result_basis == "source_predicate_mismatch" for c in conditions):
                status = D.HARD_FAIL if item.kind == CriterionKind.HARD else D.SOFT_MISS
            elif (any(c.result_basis == "source_predicate_match" for c in conditions)
                    and item.status not in {D.HARD_FAIL, D.SOFT_MISS}):
                status = D.HARD_PASS if item.kind == CriterionKind.HARD else D.SOFT_MATCH
            else:
                status = item.status  # permission/clearance cannot rewrite a predicate
            item = item.model_copy(update={"status": status,
                "evidence": item.evidence.model_copy(update={"authority": "current_party"}),
                "explanation": "共享房源资格评估：" + ("条件已满足。" if status in {D.HARD_PASS,D.SOFT_MATCH} else "条件冲突。" if status in {D.HARD_FAIL,D.SOFT_MISS} else "当前适用性仍待核实。")})
        decisions.append(item)
    hard = [d.status for d in decisions if d.kind == CriterionKind.HARD]
    soft = [d.status for d in decisions if d.kind == CriterionKind.SOFT]
    return screening.model_copy(update={"decisions": tuple(decisions),
        "overall_hard_outcome": HardOutcome.HARD_FAIL if D.HARD_FAIL in hard else HardOutcome.UNKNOWN if any(s in {D.UNKNOWN,D.UNSUPPORTED} for s in hard) else HardOutcome.HARD_PASS if hard else HardOutcome.NO_HARD_CRITERIA,
        "soft_summary": SoftSummary(match_count=soft.count(D.SOFT_MATCH), miss_count=soft.count(D.SOFT_MISS), unknown_count=soft.count(D.UNKNOWN), unsupported_count=soft.count(D.UNSUPPORTED))})


def decision_evidence(row, state, *, reports=(), context_quotes=(), eligibility_answers=(),
                      catalog_revision=None, owner_id=None, task_id=None, context_epoch=None):
    """Legacy data adapter, not another qualification implementation."""
    raw = assessment_input(row)
    by_id = {}
    for c in raw.screening.decisions if raw.screening is not None else ():
        criterion = ScreeningCriterion.model_validate({k: getattr(c, k) for k in ScreeningCriterion.model_fields})
        if not _legacy_requirement_is_current(criterion, state):
            continue
        if criterion.criterion_id in by_id and by_id[criterion.criterion_id] != criterion:
            raise ValueError("CONFLICTING_LEGACY_CRITERIA")
        by_id[criterion.criterion_id] = criterion
    criteria = tuple(by_id.values())
    return assess_candidate(raw, CandidateAssessmentContext(state=state, criteria=criteria,
        requested_rental_mode=getattr(row, "rental_mode", None),
        residential_area_match=("pass" if any(getattr(r, "code", "") in {"LOCATION_MATCHED", "SOFT_LOCATION_MATCHED"} for r in getattr(row, "match_reasons", ())) else "fail" if any(getattr(r, "code", "") == "SOFT_LOCATION_MISSED" for r in getattr(row, "match_reasons", ())) else "unknown"),
        media_present=True if getattr(row, "media", ()) else None,
        reports=tuple(reports), context_quotes=tuple(context_quotes), eligibility_answers=tuple(eligibility_answers),
        catalog_revision=catalog_revision, owner_id=str(owner_id) if owner_id is not None else None,
        task_id=str(task_id) if task_id is not None else None,
        context_epoch=str(context_epoch) if context_epoch is not None else None))


def assessment_is_current(decision, row, state=None):
    from api.domain.preference_identity import state_identity
    return bool(decision and decision.assessment_policy_version == ASSESSMENT_POLICY_VERSION
        and str(decision.listing_id) == str(row.listing_id)
        and str(decision.observation_id) == str(getattr(row, "observation_id", None))
        and decision.source_identity == assessment_input(row).source_identity
        and decision.assessment_context is not None
        and decision.assessment_context_identity == decision.assessment_context.identity
        and decision.assessment_identity == _assessment_identity(
            decision.source_identity, decision.assessment_context.identity)
        and (getattr(row, "validated_route_evidence", None) is None
            or row.validated_route_evidence.applies(assessment_input(row), decision.assessment_context, datetime.now(UTC)))
        and (state is None or decision.preference_identity == state_identity(PreferenceState.model_validate(state.model_dump(mode="json")))))


def qualified_price_for(row, *, state=None, decision=None):
    """Read a producer-issued price; raw decimal/verified-period is never enough."""
    decision = decision or getattr(row, "candidate_assessment", None)
    if not assessment_is_current(decision, row, state):
        decision = decision_evidence(row, state) if state is not None else None
    if decision is None or decision.assessment_context.scope != "personal":
        return None
    return decision.qualified_monthly_price


def snapshot_context_identity(state, owner_id, task_id, catalog_revision):
    from api.domain.preference_identity import state_identity
    canonical = PreferenceState.model_validate(state.model_dump(mode="json"))
    return _identity([ASSESSMENT_POLICY_VERSION, ASSESSMENT_SEMANTIC_REVISION, str(owner_id), str(task_id),
        canonical.revision, state_identity(canonical), catalog_revision])


def _person_identity_polarity(report):
    """Closed literal identity denials, never positive inferred qualifications.

    Mask only their negation operators for the shared provenance proof: a
    different denied identity must not poison an actual role declaration.
    Original quotations, source attribution, modality and retractions remain.
    """
    pattern = re.compile(r'(?P<subject>实际入住者|入住者|我们|我|we|I)\s*'
        r'(?P<negative>不是|并非|are not|am not)\s*'
        r'(?P<attribute>华人|中国公民|中国人|夫妻|夫妇|情侣|学生|女生|男生|女性|男性|'
        r'Chinese|a couple|a student|female|male|a woman|a man)'
        r'(?=$|[，,.。；;!！\s])|'
        r'(?P<continuation>也)(?P<continued_negative>不是|并非)'
        r'(?P<continued_attribute>华人|中国公民|中国人|夫妻|夫妇|情侣|学生|女生|男生|女性|男性)'
        r'(?=$|[，,.。；;!！\s])', re.IGNORECASE)
    matches = list(pattern.finditer(report))
    chars = list(report)
    for match in matches:
        start, end = match.span('negative' if match['negative'] else 'continued_negative')
        chars[start:end] = ' ' * (end-start)
    view = ''.join(chars)
    from api.domain.rental_user_choices import owned_assertion_scope
    denied = []
    for match in matches:
        if match['continuation'] and not any(
                previous.end() <= match.start() and previous['subject']
                and not re.search(r'[。；;!！\n]', report[previous.end():match.start()])
                for previous in matches):
            continue
        if owned_assertion_scope(view, match.start(), match.end()):
            denied.append((match['attribute'] or match['continued_attribute']).casefold())
    return view, tuple(denied)


def _current_occupant_sources(reports, *, accepted=()):
    """One role epoch for literal gender and tenant qualification projections."""
    role_change = re.compile(r"(?:帮|替|给).{0,6}(?:妹妹|姐姐|弟弟|哥哥|朋友|父母|家人|同事).{0,6}(?:找|租|住)|不是我(?:自己|本人)?(?:入)?住|入住(?:人|者)(?:换|改|是|为)|"
        r'(?:以上|上述|上面|前面)(?:只是|是)(?:我(?:的)?)?(?:朋友|同事|亲戚)的(?:情况|需求|描述)|'
        r'\b(?:actual )?(?:occupants?|tenants?) (?:are|is)\b|'
        r'(?:not me|instead|actually).{0,30}(?:sister|brother|friend|occupant)|'
        r'(?:occupant|tenant).{0,15}(?:changed|instead)', re.IGNORECASE)
    def changed(report):
        from api.domain.rental_user_choices import (
            nonself_occupant_report,
            owned_assertion_scope,
        )
        view, _ = _person_identity_polarity(report)
        return nonself_occupant_report(report) or any(
            owned_assertion_scope(view, match.start(), match.end())
            for match in role_change.finditer(report))
    changes = [i for i, report in enumerate(reports) if changed(report)]
    target_only = bool(changes or any(changed(q) for q in accepted))
    sources = tuple(reports[changes[-1]:]) if changes else tuple(reports) if target_only else (*reports, *accepted)
    if changes:
        from api.domain.rental_user_choices import _SELF_ACTORS
        from api.domain.renter_actor import DeclarationStatus, renter_declarations
        declarations = [d for d in renter_declarations(_person_identity_polarity(reports[changes[-1]])[0])
            if d.status == DeclarationStatus.AFFIRMED]
        if declarations and declarations[-1].actor in _SELF_ACTORS:
            # A proven actual-renter=self declaration restores self, not the
            # poster's unrelated self description in a foreign-occupant epoch.
            target_only = False
    return sources, target_only


def _person_nominal_clause(clause):
    """Read-view syntax only; original complete report has already been proved."""
    return re.sub(r'^\s*(?:(?:但是|但|不过|其实|实际上)\s*|(?:but|however|actually)\s+)',
        '', clause.strip(), flags=re.IGNORECASE).rstrip('.。!！')


def reported_roommate(reports, *, accepted=()):
    from api.domain.rental_user_choices import memoized_report_literal
    return memoized_report_literal(_uncached_reported_roommate, reports, accepted=accepted)


def _uncached_reported_roommate(reports, *, accepted=()):
    """Only literal occupant reports; no inference from names/landlords/examples."""
    sources, target_only = _current_occupant_sources(reports, accepted=accepted)
    count = r"(?:(?:[12两一]个)|一位|两位|俩)?\s*"
    target = rf"(?:实际)?入住(?:人|者)(?:是|为)?\s*{count}"
    subject = target if target_only else rf"(?:我(?:们)?\s*(?:是)?\s*{count}|{target}|我和(?:姐姐|妹妹|哥哥|弟弟|朋友|同事|室友|伴侣)(?:两个|两位|俩))"
    subject = r'(?:(?:但|但是|不过|其实|实际上)\s*)?' + subject
    from api.domain.rental_user_choices import (
        asserted_user_choice_topics,
        project_user_choices,
    )
    found = set()
    for report_index, report in enumerate(sources):
        current_found = set()
        _, denied = _person_identity_polarity(report)
        denied_gender = {'female' for value in denied if value in {'女生', '女性', 'female', 'a woman'}} | {
            'male' for value in denied if value in {'男生', '男性', 'male', 'a man'}}
        if target_only and not re.search(r'(?:实际)?入住(?:人|者)(?:是|为)?我|(?:实际)?入住(?:人|者)(?:不是|并非)', report):
            denied_gender = set()
        projected = project_user_choices((report,))
        projected_gender = {f.value for f in projected if f.topic == 'occupant_gender'}
        projected_asserted = 'occupant_gender' in asserted_user_choice_topics((report,))
        # A bare self context cannot override an already different occupant.
        if target_only and not re.search(r"(?:实际)?入住(?:人|者)?(?:的)?(?:是|为)我", report):
            projected_gender = {f.value for f in project_user_choices(tuple(sources[:report_index+1])) if f.topic == 'occupant_gender'}
            projected_asserted = 'occupant_gender' in asserted_user_choice_topics(tuple(sources[:report_index+1]))
        report = re.sub(r'''“[^”]*”|「[^」]*」|『[^』]*』|"[^"\n]*"''', "", report)
        for clause_match in re.finditer(r"[^，,。；;\n]+", report):
            clause = clause_match.group()
            left = max((report.rfind(p, 0, clause_match.start()) for p in "。；;\n"), default=-1) + 1
            if re.search(r"广告|房源|屋主说|房东说|朋友说|他说|她说|有人说|假设|如果|比如|例如|\b(?:if|suppose|advertisement|listing|said)\b", report[left:clause_match.start()], re.IGNORECASE):
                continue
            if re.search(r"朋友说|朋友說|他说|她说|有人说|广告|房源|屋主说|房东说|someone said|my friend said|advertisement|listing", clause, re.IGNORECASE):
                continue
            if re.search(r"假设|如果|要是|比如|例如|不是|并非|不确定|吗|么|whether|suppose|if\b|[?？]", clause, re.IGNORECASE):
                continue
            from api.domain.rental_user_choices import owned_assertion_scope
            if not owned_assertion_scope(report, clause_match.start(), clause_match.end()):
                continue
            for match in re.finditer(subject + r"(女生|男生|女性|男性)", clause):
                current_found.add("female" if match.group(1) in {"女生", "女性"} else "male")
            described = re.fullmatch(subject + _PERSON_ORIGIN_ADJECTIVE
                + r'(?:华人|华裔)?(?P<gender>女生|男生|女性|男性)', _person_nominal_clause(clause))
            if described is not None:
                from api.domain.rental_user_choices import owned_assertion_scope
                if owned_assertion_scope(report, clause_match.start(), clause_match.end()):
                    current_found.add('female' if described['gender'].startswith('女') else 'male')
            english_subject = (r"(?:actual (?:occupants?|tenants?) (?:are|is)|(?:occupants?|tenants?) (?:are|is))" if target_only else
                r"(?:I am|I['’]m|we are|actual (?:occupants?|tenants?) (?:are|is)|(?:occupants?|tenants?) (?:are|is))")
            for match in re.finditer(english_subject + r"\s+(?:(?:a|one|two|2)\s+)?(female|male|women|men|woman|man|girls?|boys?)\b", clause, re.IGNORECASE):
                current_found.add("female" if match.group(1).lower() in {"female", "women", "woman", "girl", "girls"} else "male")
            described = re.fullmatch(english_subject + r'\s+(?:(?:a|one|two|2)\s+)?'
                + _PERSON_ORIGIN_ADJECTIVE_EN + r'\s+(?:Chinese\s+)?'
                + r'(?P<gender>female|male|women|men|woman|man|girls?|boys?)', _person_nominal_clause(clause), re.IGNORECASE)
            if described is not None:
                from api.domain.rental_user_choices import owned_assertion_scope
                if owned_assertion_scope(report, clause_match.start(), clause_match.end()):
                    current_found.add('female' if described['gender'].lower() in {'female','women','woman','girl','girls'} else 'male')
        if current_found or projected_asserted:
            found = current_found | projected_gender
        # A current literal denial can withdraw an old qualification; it does
        # not establish the opposite gender or grant any new eligibility.
        found -= denied_gender
    # Contradictions in the latest actual assertion stay unknown; older reports
    # do not silently erase a newer explicit current-person correction.
    return next(iter(found)) if len(found) == 1 else None


def explicit_conflict_inspection(message):
    """An explicit exception authorizes measurement, never suitability or edits."""
    if re.search(r"不要|不用|别查|别算|先不|假设|例如|比如", message):
        return False
    return bool(re.search(r"即使|虽然|不符合|还是想|仍想|也想", message)
        and re.search(r"不符合|不能煮|不可煮|禁煮|限男|限女|只招|不适合", message)
        and re.search(r"查|算|计算|看看", message)
        and re.search(r"通勤|路程|路线|多久", message))


def _asserted_source_clause(source, start, end):
    left = max((source.rfind(p, 0, start) for p in "，,。；;！？!?\n"), default=-1) + 1
    boundaries = [i for p in "，,。；;！？!?\n" if (i := source.find(p, end)) >= 0]
    right = min(boundaries) + 1 if boundaries else len(source)
    scope = source[left:right]
    return not re.search(r"假设|如果|例如|比如|例子|是否|[?？]|\b(?:if|suppose|hypothetically|whether)\b", scope, re.IGNORECASE)


def _decision_from_input(row, state, *, reports=(), context_quotes=(), eligibility_answers=(), personal=True):
    from api.domain.preferences import COOKING_ALLOWED_ALIASES, redundant_cooking_policy
    from api.domain.preferences import PreferenceField as F
    oid = str(getattr(row, "observation_id", "unknown"))
    restrictions = []
    for reason in getattr(row, "hard_failure_reasons", ()):
        restrictions.append(RestrictionEvidence(condition="screening", outcome="conflict",
            field="screening", quote=str(getattr(reason, "code", reason)), reference=f"observation:{oid}:screening"))
    prefs = {p.field: p for p in state.values}
    cooking = prefs.get(F.COOKING_REQUIRED)
    policy = prefs.get(F.POLICY_COOKING)
    requires_cooking = bool(cooking and cooking.strength == "hard" and cooking.value is True) or bool(
        policy and not redundant_cooking_policy(state) and policy.strength == "hard"
        and str(policy.value).strip().casefold() in COOKING_ALLOWED_ALIASES)
    # Accepted source evidence survives compact dialogue windows. Contradictory
    # reports still yield unknown; never guess the occupant from the landlord.
    roommate = reported_roommate(reports)
    active_answers = {a.topic: a for a in eligibility_answers if a.status == "answered"}
    if roommate is None and "occupant_gender" in active_answers:
        roommate = active_answers["occupant_gender"].value
    from api.domain.cooking_need import CookingMinimum, effective_cooking_minimum
    full_cooking = requires_cooking and effective_cooking_minimum(state) == CookingMinimum.NORMAL
    facts = getattr(row, "advisor_evidence", None)
    text = f"{getattr(row, 'title', '') or ''}\n{getattr(row, 'description', '') or ''}"
    multiple = bool(facts and (facts.multiple_addresses or facts.privacy_conflict)) or bool(re.search(
        r"另有|另外|also available|(?:普通房|common room).{0,60}(?:主人房|master room)|(?:主人房|master room).{0,60}(?:普通房|common room)", text, re.IGNORECASE))
    for field in ("title", "description"):
        source = getattr(row, field, None) or ""
        rules = []
        if requires_cooking:
            rules.append(("cooking", r"不(?:可以|能|可|准|允许)?(?:煮饭|做饭|烹饪|煮)|禁止(?:煮饭|做饭|烹饪)|无煮(?![饭食]?(?:限制|要求))[饭食]?|no cooking|cooking (?:is )?not allowed"))
        if full_cooking:
            rules.append(("cooking", r"(?:只能|只可|仅可|仅限|只限)(?:以)?\s*(?:小煮|煮面(?:汤)?(?:类)?|加热)|不(?:能|可以|可|准|允许)(?:煎炒炸|炒菜)|light cooking only|only light cooking"))
        if roommate == "female":
            rules.append(("roommate_occupant", r"(?:只(?:限|招|收|租)?|仅限?|限|招|租给?)\s*(?:(?:\d+|[一二两三四五六七八九十]+)(?:个|位|名)?)?\s*男(?:学生|生|性|士)|\bmale(?: tenants?)? only\b"))
        elif roommate == "male":
            rules.append(("roommate_occupant", r"(?:只(?:限|招|收|租)?|仅限?|限|招|租给?)\s*(?:(?:\d+|[一二两三四五六七八九十]+)(?:个|位|名)?)?\s*女(?:学生|生|性|士)|\bfemale(?: tenants?)? only\b"))
        occupants = prefs.get(F.HOUSEHOLD_OCCUPANTS)
        if occupants and occupants.value == 1:
            rules.append(("roommate_occupant", r"(?:只限|仅限|只招|限)(?:夫妇|夫妻|情侣)"))
        for condition, pattern in rules:
            for match in re.finditer(pattern, source, re.IGNORECASE):
                if not _asserted_source_clause(source, match.start(), match.end()):
                    continue
                prefix = source[max(0, match.start()-8):match.start()]
                if re.search(r"不是|并非|取消|不再|并不|不是说|not\s+$|不$", prefix, re.IGNORECASE):
                    continue
                if condition == "cooking" and not full_cooking:
                    # A local parenthetical exception qualifies THIS prohibition;
                    # do not turn a different room's permission into this offer.
                    suffix = re.split(r"[。；;\n]", source[match.end():match.end()+80])[0]
                    if re.match(r"\s*[（(，,：:]*\s*(?:但|不过)?\s*(?:可以|可|允许|能)\s*小煮", suffix):
                        continue
                restrictions.append(RestrictionEvidence(condition=condition,
                    outcome="unknown" if multiple else "conflict", field=field,
                    quote=match.group(), span=match.span(), reference=f"observation:{oid}:{field}"))
    # Source-authored tags are evidence too, but never infer a tenant from a
    # landlord or convert contradictory/multi-offer tags into a hard exclusion.
    tags = tuple(getattr(facts, "source_tags", ()))
    gender_tags = {tag.quote.strip(): tag for tag in tags
        if tag.quote.strip() in {"限男生", "限女生"}}
    opposite = "限男生" if roommate == "female" else "限女生" if roommate == "male" else None
    if opposite in gender_tags:
        tag = gender_tags[opposite]
        affirmative_other = "女生" if opposite == "限男生" else "男生"
        contradictory = len(gender_tags) > 1 or bool(re.search(
            r"男女不限|男女均可|不限(?:性别|男女)|"
            r"(?:不是|并非|取消|不再)\s*(?:只限|仅限|只招|限|招)\s*(?:男生|女生|男性|女性)|"
            r"\bnot\s+(?:male|female)(?: tenants?)? only\b|"
            r"(?:只限|仅限|只招|限|招)\s*(?:一位|一个|1位|1个)?\s*" + affirmative_other
            + (r"|\bfemale(?: tenants?)? only\b" if opposite == "限男生" else r"|\bmale(?: tenants?)? only\b"),
            text, re.IGNORECASE))
        restrictions.append(RestrictionEvidence(condition="roommate_occupant",
            outcome="unknown" if multiple or contradictory else "conflict",
            field=tag.field, quote=tag.quote, span=(0, len(tag.quote)),
            reference=f"observation:{oid}:{tag.field}"))
    cooking_prohibited = {"不可煮", "不能煮", "不可以煮", "禁煮", "禁止煮饭", "禁止做饭", "不可做饭", "不能做饭"}
    light_only = {"只能小煮", "只可小煮", "仅可小煮", "light cooking only"}
    for tag in tags:
        quote = tag.quote.strip()
        if not requires_cooking or not (quote in cooking_prohibited or full_cooking and quote in light_only):
            continue
        # A source-level negative cannot override room-specific permissions or
        # body qualifications. Preserve it for consultation as disputed evidence.
        contradictory = bool(re.search(
            r"(?<![不无])(?:可(?:以)?|能|允许)(?:小煮|煮|做饭)|"
            r"(?:不是|不再|取消|并非)\s*(?:禁止|不可|不能|不可以)(?:煮|做饭)|"
            r"(?<!not )cooking (?:is )?allowed|light cooking", text, re.IGNORECASE))
        restrictions.append(RestrictionEvidence(condition="cooking",
            outcome="unknown" if multiple or contradictory else "conflict",
            field=tag.field, quote=tag.quote, span=(0, len(tag.quote)),
            reference=f"observation:{oid}:{tag.field}"))
    comparable = getattr(row, "monthly_rent_sgd", None)
    offers = tuple(RentalOfferEvidence(
        offer_id=f"{oid}:" + hashlib.sha256((o.text + repr(o.source_spans)).encode()).hexdigest()[:16],
        occupants=o.occupants, monthly_total=o.monthly_total, quote=o.text,
        source_spans=o.source_spans, period_basis=o.period_basis, period_context=o.period_context,
        accommodation_scope="unresolved_within_advertisement" if multiple else "single_room_advertisement")
        for o in getattr(facts, "advertised_offers", ()))
    fields = getattr(row, "advertised_price_fields", ())
    issues = []
    party_pref = prefs.get(F.HOUSEHOLD_OCCUPANTS)
    party = party_pref.value if party_pref else 2 if any(p.field == F.TWO_OCCUPANTS_REQUIRED and p.value is True for p in state.values) else None
    if party == 2 and row.two_occupant_rent_sgd is not None:
        comparable = row.two_occupant_rent_sgd
    if party is None and "occupants" in active_answers:
        party = int(active_answers["occupants"].value)
    from api.domain.rental_price_evidence import compatible_monthly_price_proofs
    # Local source proofs, not normalization or a whole-paragraph offer parser,
    # determine whether this amount belongs to the actual party and room.
    whole_unit = getattr(facts, "privacy", None) == "whole_unit" if facts is not None else row.listing_type == "whole_unit"
    matching_price_proofs = (compatible_monthly_price_proofs(row, occupants=party, amount=comparable)
        if personal and (party is not None or whole_unit) and comparable is not None else ())
    canonical = getattr(row, "canonical_owner_monthly_source", None)
    if (not matching_price_proofs and personal and whole_unit and not multiple
            and canonical is not None and canonical.listing_id == str(row.listing_id)
            and canonical.observation_id == str(row.observation_id)
            and canonical.amount == comparable and len(canonical.owner_identity_sha256) == 64
            and canonical.publication_receipt_id
            and not offers and (facts is None or facts.monthly_status != "conflict")
            and not re.search(r"租金面议|房租面议|rent negotiable|price on (?:request|application)", text, re.IGNORECASE)):
        matching_price_proofs = (canonical,)
    object_conflict = facts is not None and facts.offer_object.kind == "commercial"
    if object_conflict:
        matching_price_proofs = ()
    if comparable is not None and (multiple or not matching_price_proofs):
        comparable = None
        issues.append("monthly_offer_not_linked_to_requested_party")
    if fields and comparable is None:
        issues.append("normalized_amount_not_linked_to_requested_party_monthly_offer")
    if fields and re.search(r"(?:租金|价格|房租)\s*面议|rent negotiable|price on (?:request|application)", text, re.IGNORECASE):
        issues.append("normalized_amount_with_negotiable_source_price")
    if multiple:
        issues.append("multiple_offer_association_unresolved")
    for field in fields:
        field_parties = {2} if field.field == "two_occupant_rent_sgd" else {None, 1}
        quoted = {o.monthly_total for o in offers if o.occupants in field_parties and o.monthly_total is not None}
        if not multiple and quoted and field.amount not in quoted:
            issues.append("normalized_price_disagrees_with_same_scope_monthly_offer")
    if (facts and facts.monthly_status == "conflict") or "normalized_price_disagrees_with_same_scope_monthly_offer" in issues:
        comparable = None
    result = RentalDecision(listing_id=str(row.listing_id), observation_id=oid,
        automatic_route="excluded_known_conflict" if any(r.outcome == "conflict" for r in restrictions) else "eligible_for_measurement",
        restrictions=tuple(restrictions), advertised_fields=fields, offers=offers, price_issues=tuple(issues),
        source_tags=tags,
        comparable_monthly_total=comparable,
        qualified_monthly_price=(QualifiedMonthlyPrice(amount=comparable, occupants=party,
            room=matching_price_proofs[0].room,
            basis="whole_unit_monthly" if whole_unit else "unmarked_single_room_monthly"
                if all(p.occupants is None for p in matching_price_proofs) else "source_party_monthly",
            proofs=matching_price_proofs) if comparable is not None and matching_price_proofs else None),
        price_status="conflict" if (facts and facts.monthly_status == "conflict") or "normalized_price_disagrees_with_same_scope_monthly_offer" in issues else "comparable" if comparable is not None else "party_or_period_unknown")

    conditions = _eligibility_conditions(row, state, result, roommate=roommate,
        multiple=multiple, reports=reports, context_quotes=context_quotes, eligibility_answers=eligibility_answers)
    if facts is not None and personal:
        requested_mode = prefs.get(F.RENTAL_MODE)
        incompatible = (requested_mode is not None and requested_mode.value == 'whole_unit'
            and facts.privacy in {'bedspace', 'shared_room', 'private_room'})
        if object_conflict or incompatible:
            obj = facts.offer_object
            conditions = (*conditions, RentalCondition(topic='offered_object', outcome='conflict',
                field=obj.field, quote=obj.quote or facts.privacy,
                reference=f'observation:{oid}:{obj.field}'))
    eligibility = ("excluded" if any(c.outcome == "conflict" for c in conditions) else
        "needs_clarification" if any(c.outcome in {"needs_user", "needs_source"} for c in conditions) else "eligible")
    return result.model_copy(update={"conditions": conditions, "eligibility": eligibility,
        "automatic_route": "excluded_known_conflict" if eligibility == "excluded" else "eligible_for_measurement"})


SOURCE_POLICY_RESTRICTIONS = {
    'pets': r"\bno pets?\b|(?:禁止|不允许|不可|不能)(?:养|带)?宠物|谢绝宠物",
    'smoking': r"禁止(?:吸烟|抽烟)|禁烟|不(?:允许|准|可|能)(?:吸烟|抽烟)|no smok(?:ing|ers?)|non[- ]smok(?:ing|ers?)(?: tenants?)? only",
    'overnight_visitors': r"\bno overnight (?:guests?|visitors?)\b|(?:禁止|不允许|不可)(?:朋友|访客|客人)?(?:过夜|留宿)|谢绝留宿",
    'visitors': r"(?:不(?:可以|可|能|允许)?(?:带|接待)?访客|谢绝访客|不接受访客|禁止(?:带)?访客|无访客|禁访客|不(?:可以|可|能|允许)?带(?:人|朋友(?:回家)?)|no visitors|visitors (?:are )?not allowed)",
}


def source_condition_matches(pattern, source):
    for match in re.finditer(pattern, source, re.IGNORECASE):
        if not _asserted_source_clause(source, match.start(), match.end()):
            continue
        prefix = source[max(0, match.start()-12):match.start()]
        if re.search(r"(?:不是|并非|不再|取消|不限|(?:not|no|without)\s+|不)\s*$", prefix, re.IGNORECASE):
            continue
        if re.match(r"\s+(?:restrictions?|limitations?)\b", source[match.end():], re.IGNORECASE) and match.group().lower().startswith("no "):
            continue
        yield match


def _eligibility_conditions(row, state, decision, *, roommate, multiple, reports, context_quotes, eligibility_answers=()):
    """Do not merge no-known-conflict with proved compatible restrictions.

    Advertisement conditions are read independently of whether the user has
    already mentioned the topic. Unknown user choices and unknown property facts
    require different work, while raw contradictory/multi-room rules remain scoped.
    """
    from api.domain.preferences import PreferenceField as F
    prefs = {p.field: p for p in state.values}
    from api.domain.rental_user_choices import project_user_choices
    reported_choices = {fact.topic: fact.value for fact in project_user_choices(reports)}
    answers = {**reported_choices, **{a.topic: a.value for a in eligibility_answers if a.status == "answered"}}
    if answers.get("visitors") in {"not_required", "flexible"}:
        answers["visitors"] = "accept_restriction"
    elif answers.get("visitors") == "required":
        answers["visitors"] = "refuse_restriction"
    oid = decision.observation_id
    acknowledgements = {a.field for a in state.consultation.acknowledgements
        if a.status == "flexible" and a.field not in prefs}
    conditions = [RentalCondition(topic=r.condition, outcome="conflict" if r.outcome == "conflict" else "needs_source",
        field=r.field, quote=r.quote, span=r.span, reference=r.reference)
        for r in decision.restrictions]
    sources = [(field, getattr(row, field, None) or "") for field in ("title", "description")]
    sources.extend((tag.field, tag.quote) for tag in decision.source_tags)
    def add(topic, field, source, match, *, outcome, required=None, user_field=None, result_basis="source_predicate_match"):
        conditions.append(RentalCondition(topic=topic, outcome="needs_source" if multiple else outcome,
            field=field, quote=match.group(), span=match.span(),
            reference=f"observation:{oid}:{field}", required_value=required,
            user_field=user_field.value if user_field else None,
            result_basis=result_basis if outcome == "pass" and not multiple else "eligibility_clearance"))
    literal_matches = source_condition_matches
    gender_pattern = r"(?:只(?:限|招|收|租)?|仅限?|限|招|租给?)\s*(?:(?:\d+|[一二两三四五六七八九十]+)(?:个|位|名)?)?\s*(男(?:学生|生|性|士)|女(?:学生|生|性|士))|\b(male|female)(?: tenants?)? only\b|\bonly\s+(male|female|women|men|ladies)(?:\s+tenants?)?\b|\b(women|men|ladies)\s+only\b"
    # Opposing tags, body overrides and multiple-offer association cannot prove
    # either incompatibility or eligibility for a specific room.
    gender_values = set()
    gender_hits = []
    for field, source in sources:
        for match in literal_matches(gender_pattern, source):
            word = next(word for word in match.groups() if word)
            gender = "female" if word.startswith("女") or word.lower() in {"female", "women", "ladies"} else "male"
            gender_values.add(gender)
            gender_hits.append((field, source, match, gender))
    # Tenant-targeted attributes are not necessarily adjacent to gender.
    # Keep the gender atom distinct: its presence never covers an unparsed
    # employment/schedule qualifier between the target operator and person.
    targeted_descriptors = []
    target_pattern = re.compile(
        r"(?:租房给|出租给|(?:只|仅)(?:租|招)(?:房)?给?|仅限|限租|招租)\s*"
        r"(?P<descriptor>[^，,。；;！!？?\n]{0,40}?)(?P<gender>女性|男性|女士|男士|女生|男生)", re.IGNORECASE)
    for field, source in sources:
        for targeted in target_pattern.finditer(source):
            if not _asserted_source_clause(source, targeted.start(), targeted.end()):
                continue
            prior = source[max(0, targeted.start()-12):targeted.start()]
            if re.search(r"不是|并非|不再|取消|不|\bnot\s*$", prior, re.IGNORECASE):
                continue
            if (re.search(r"屋主|房东|室友|同屋|landlord|owner|roommate", targeted.group('descriptor'), re.IGNORECASE)
                    or re.match(r"\s*(?:屋主|房东|室友|同屋|landlord|owner|roommate)", source[targeted.end('gender'):], re.IGNORECASE)):
                continue
            # Source attribution/conditional markers within the target are not
            # an asserted tenant condition either.
            if re.search(r"假设|如果|例如|比如|是否", targeted.group()):
                continue
            # A Match over the full source preserves exact source offsets.
            atom = re.compile(r"女性|男性|女士|男士|女生|男生").search(source, targeted.start('gender'))
            if atom is None:
                continue
            gender = 'female' if atom.group().startswith('女') else 'male'
            gender_values.add(gender)
            gender_hits.append((field, source, atom, gender))
            if targeted.group('descriptor').strip():
                targeted_descriptors.append((field, source, targeted.span('descriptor')))
    unrestricted = bool(re.search(r"男女不限|男女均可|不限(?:性别|男女)|\b(?:any gender|all genders)\b", " ".join(s for _, s in sources), re.IGNORECASE))
    for field, source, match, gender in gender_hits:
        ambiguous = len(gender_values) > 1 or unrestricted or any(
            r.condition == "roommate_occupant" and r.outcome == "unknown" for r in decision.restrictions)
        outcome = "needs_source" if ambiguous else "needs_user" if roommate is None else "pass" if roommate == gender else "conflict"
        add("occupant_gender", field, source, match, outcome=outcome, required=gender)
    rules = (
        ("cooking", F.COOKING_REQUIRED, r"不(?:可以|能|可|准|允许)?(?:煮饭|做饭|烹饪|煮)|禁止(?:煮饭|做饭|烹饪)|禁煮|no cooking|cooking (?:is )?not allowed", False),
        ("cooking", F.COOKING_REQUIRED, r"(?:只能|只可|仅可|仅限|只限)(?:以)?\s*(?:小煮|煮面(?:汤)?(?:类)?|加热)|不(?:能|可以|可|准|允许)(?:煎炒炸|炒菜)|light cooking only|only light cooking", "light"),
        ("visitors", F.POLICY_VISITORS, SOURCE_POLICY_RESTRICTIONS['visitors'], False),
        ("landlord_resident", F.LANDLORD_RESIDENT_ACCEPTED, r"(?:与|和|跟)?(?:男|女)?(?:屋主|房东)(?:\s*[12一二]\s*对\s*[12一二])?(?:同住|合住|住在|居住)|(?:屋主|房东)(?:会|也)?住(?:在)?(?:这里|里面|屋内|家里|同一套)|(?:live|stay|living|staying) with (?:the )?(?:[12]:[12]\s+)?(?:(?:female|male)\s+)?(?:landlord|owner)|(?:landlord|owner) (?:lives|stays|is living|is staying) (?:here|in|with)|\blive[- ]in landlord\b|\bowner[- ]occupied\b", True),
    )
    for topic, user_field, pattern, required in rules:
        pref = prefs.get(user_field)
        # A legacy cooking policy is still an accepted preference, not a new
        # unknown simply because the boolean field has not been materialized.
        if topic == "cooking" and pref is None:
            pref = prefs.get(F.POLICY_COOKING)
        for field, source in sources:
            for match in literal_matches(pattern, source):
                if topic == "landlord_resident" and re.search(r"没有|无|不与|不和|不跟|不", source[max(0, match.start()-3):match.start()]):
                    continue
                outcome = "needs_user" if pref is None and user_field not in acknowledgements else "pass"
                if pref is None and topic in answers:
                    value = answers[topic]
                    if topic in {"landlord_resident", "visitors"}:
                        outcome = "pass" if value == "accept_restriction" else "conflict"
                    elif topic == "cooking":
                        suffix = re.split(r"[。；;\n]", source[match.end():match.end()+80])[0]
                        light_exception = bool(re.match(r"\s*[（(，,：:]*\s*(?:但|不过)?\s*(?:可以|可|允许|能)\s*小煮", suffix))
                        outcome = "conflict" if ((required is False and value != "none" and not (value == "light" and light_exception)) or (required == "light" and value == "normal")) else "pass"
                if pref is not None:
                    if topic == "landlord_resident" and pref.value is False and pref.strength == "hard":
                        outcome = "conflict"
                    elif topic == "visitors" and pref.strength == "hard":
                        value = str(pref.value).casefold()
                        if value not in {"false", "none", "not_required", "flexible", "no_visitors", "不要求", "不需要", "无访客", "不带访客", "禁止访客"}:
                            outcome = "conflict"
                    elif topic == "cooking":
                        from api.domain.cooking_need import (
                            CookingMinimum,
                            effective_cooking_minimum,
                        )
                        from api.domain.preferences import COOKING_ALLOWED_ALIASES
                        needs_cooking = pref.strength == "hard" and (pref.value is True or str(pref.value).strip().casefold() in COOKING_ALLOWED_ALIASES)
                        light_minimum = effective_cooking_minimum(state) == CookingMinimum.LIGHT
                        suffix = re.split(r"[。；;\n]", source[match.end():match.end()+80])[0]
                        light_exception = bool(re.match(r"\s*[（(，,：:]*\s*(?:但|不过)?\s*(?:可以|可|允许|能)\s*小煮", suffix))
                        if any(r.condition == "cooking" and r.outcome == "unknown" for r in decision.restrictions):
                            outcome = "needs_source"
                        elif needs_cooking and ((required is False and not (light_minimum and light_exception)) or (required == "light" and not light_minimum)):
                            outcome = "conflict"
                # Source predicate relation is independent of HARD admission.
                # A soft mismatch is still a mismatch, never an earned reward.
                relation = None
                if pref is not None:
                    if topic == "cooking" and (pref.value is True or str(pref.value).strip().casefold() in COOKING_ALLOWED_ALIASES):
                        relation = light_minimum and (required == "light" or light_exception)
                    elif topic == "landlord_resident" and pref.value is False or topic == "visitors" and pref.value in {True, "required", "allowed", "允许访客"}:
                        relation = False
                basis = ("eligibility_clearance" if relation is None else
                    "source_predicate_match" if relation else "source_predicate_mismatch")
                add(topic, field, source, match, outcome=outcome,
                    required=str(required).lower(), user_field=user_field, result_basis=basis)
    # Occupancy-specific admission is independent of the quoted total rent.
    occupants = prefs.get(F.HOUSEHOLD_OCCUPANTS)
    party_size = occupants.value if occupants else 2 if any(p.field == F.TWO_OCCUPANTS_REQUIRED and p.value is True for p in state.values) else int(answers["occupants"]) if answers.get("occupants") in {"1", "2"} else None
    # Ground person-role statements only, not examples, landlords or inferred
    # nationalities/relationships. The same role reset as occupant gender applies.
    user_sources, target_only = _current_occupant_sources(reports)
    # Only complete owned reports establish actual-tenant qualifications.
    # Budget snippets and unverified notes are never identity authority.
    from api.domain.rental_user_choices import owned_assertion_clauses
    clause_records = []
    denied_at = {}
    for index, report in enumerate(user_sources):
        _, denials = _person_identity_polarity(report)
        if not target_only or re.search(r'(?:实际)?入住(?:人|者)(?:不是|并非)', report):
            for denial in denials:
                denied_at[denial] = index
        for original_clause, _, _ in owned_assertion_clauses(report):
            clause = _person_nominal_clause(original_clause)
            if (not target_only or re.match(r'(?:实际)?入住(?:人|者)(?:是|为)', clause)
                    or re.match(r'(?:the )?actual (?:occupants?|tenants?) (?:are|is)\b', clause, re.IGNORECASE)):
                clause_records.append((index, clause))
    def current_qualification(terms):
        cutoff = max((denied_at.get(term, -1) for term in terms), default=-1)
        return [clause for index, clause in clause_records if index > cutoff]
    user_clauses = current_qualification(('学生', 'a student'))
    explicit_student = any(re.search(r"(?:我是|实际入住者是|入住者是|我们是).{0,18}学生|\b(?:I am|we are|actual occupants? (?:are|is)) (?:a |two )?(?:[A-Za-z]+ )*students?\b", c, re.IGNORECASE) for c in user_clauses)
    explicit_couple = any(re.search(r"(?:我们|实际入住者|入住者)(?:是|为)(?:夫妻|夫妇|情侣)|\b(?:we are|actual occupants? are) (?:a )?(?:married couple|couple)\b", c, re.IGNORECASE)
        or re.fullmatch(r'(?:我们|实际入住者|入住者)(?:是|为)'
            + _PERSON_ORIGIN_ADJECTIVE + r'(?:(?:华人|中国人|中国公民))?(?:夫妻|夫妇|情侣)', c.strip())
        or re.fullmatch(r'(?:we are|actual occupants? are)\s+(?:a\s+)?'
            + _PERSON_ORIGIN_ADJECTIVE_EN + r'\s+(?:Chinese\s+)?(?:married\s+)?couple', c.strip(), re.IGNORECASE)
        for c in current_qualification(('夫妻', '夫妇', '情侣', 'a couple')))
    for field, source in sources:
        for match in literal_matches(r"(?:只(?:限|招|住|租)?|仅限|限)\s*(?:1|一)(?:个|位|名)?人|(?:single occupancy|one (?:person|occupant)) only", source):
            outcome = "needs_user" if party_size is None else "conflict" if party_size > 1 else "pass"
            add("occupants", field, source, match, outcome=outcome, required="1", user_field=F.HOUSEHOLD_OCCUPANTS)
        for match in literal_matches(r"(?:只(?:限|招|收|租)?|仅限?|限)\s*(?:华人|中国人|中国公民|学生|夫妇|夫妻|情侣)|(?:Chinese(?: tenants?)?|students?|couples?) only", source):
            # Never infer race/nationality/relationship from language, a name,
            # school or a travelling companion. Ask optionally only if material.
            rule = match.group().casefold()
            exact_qualification = next((term for term in ("中国公民", "中国人", "华人") if term in rule), None)
            explicit_qualification = bool(exact_qualification and any(re.search(
                r"(?:我是|我们是|实际入住者是|入住者是)\s*" + exact_qualification + r"(?:[，,。；;\s]|$)", c)
                or re.fullmatch(r'(?:我是|我们是|实际入住者是|入住者是)\s*'
                    + _PERSON_ORIGIN_ADJECTIVE + r'\s*' + exact_qualification
                    + r'(?:女生|男生|女性|男性|夫妻|夫妇|情侣)?', c.strip())
                for c in current_qualification((exact_qualification,))))
            if "chinese" in rule:
                explicit_qualification = any(re.search(r"\b(?:I am|we are|actual occupants? (?:are|is)) Chinese\b", c, re.IGNORECASE)
                    or re.fullmatch(r'(?:I am|we are|actual occupants? (?:are|is))\s+(?:a\s+)?'
                        + _PERSON_ORIGIN_ADJECTIVE_EN + r'\s+Chinese(?:\s+(?:(?:married\s+)?couple|woman|man|women|men|female|male))?', c.strip(), re.IGNORECASE)
                    for c in current_qualification(('华人', 'chinese')))
            matched = bool((re.search(r"学生|students?", rule) and explicit_student)
                or (re.search(r"夫妻|夫妇|情侣|couples?", rule) and explicit_couple) or explicit_qualification)
            # An explicit incompatible single-occupant report does not satisfy
            # a couples-only rule; otherwise keep personal eligibility unknown.
            outcome = "pass" if matched else "conflict" if party_size == 1 and re.search(r"夫妻|夫妇|情侣|couples?", rule) else "needs_user"
            add("tenant_qualification", field, source, match, outcome=outcome, required=match.group())
    for field, source in sources:
        for match in literal_matches(r"\bno (?:couples?|couple rooms?)\b|不(?:租|接受|招)(?:夫妻|夫妇|情侣)", source):
            outcome = "pass" if party_size == 1 else "conflict" if explicit_couple else "needs_user"
            add("tenant_qualification", field, source, match, outcome=outcome, required="not_a_couple")
        for match in literal_matches(SOURCE_POLICY_RESTRICTIONS['overnight_visitors'], source):
            visitors = prefs.get(F.POLICY_VISITORS)
            no_visitors_needed = visitors is not None and str(visitors.value).casefold() in {"false", "none", "not_required", "flexible", "no_visitors", "不要求", "不需要", "无访客", "不带访客", "禁止访客"}
            outcome = "pass" if no_visitors_needed or F.POLICY_VISITORS in acknowledgements else "needs_user"
            if visitors is None and "overnight_visitors" in answers:
                outcome = "pass" if answers["overnight_visitors"] == "accept_restriction" else "conflict"
            add("overnight_visitors", field, source, match, outcome=outcome, required="no_overnight_visitors", user_field=F.POLICY_VISITORS)
        for match in literal_matches(SOURCE_POLICY_RESTRICTIONS['pets'], source):
            pets = prefs.get(F.HOUSEHOLD_PETS)
            outcome = "needs_user"
            if pets is not None:
                value = str(pets.value).casefold()
                pet_choices = {f.value for f in project_user_choices((pets.evidence_text,)) if f.topic == "pets"}
                negative_legacy_proven = ("no_pets" in pet_choices and str(pets.value) in pets.evidence_text)
                if value in {"none", "no", "false", "无", "没有"} or negative_legacy_proven:
                    outcome = "pass"
                elif value in {"cat", "dog", "cat,dog", "dog,cat"} or "has_pets" in pet_choices:
                    outcome = "conflict"
            if pets is None and "pets" in answers:
                outcome = "pass" if answers["pets"] == "no_pets" else "conflict"
            add("pets", field, source, match, outcome=outcome, required="no_pets", user_field=F.HOUSEHOLD_PETS)
    for field, source in sources:
        for match in literal_matches(SOURCE_POLICY_RESTRICTIONS['smoking'], source):
            choice = answers.get('smoking')
            outcome = 'needs_user' if choice is None else 'pass' if choice == 'no_smoking' else 'conflict'
            add('smoking', field, source, match, outcome=outcome, required='no_smoking')
    budget = any(f in prefs for f in (F.BUDGET_MAX_MONTHLY_SGD, F.BUDGET_TARGET_MONTHLY_SGD, F.TWO_OCCUPANT_BUDGET))
    if budget and decision.price_status != "comparable":
        conditions.append(RentalCondition(topic="party_monthly_price", outcome="needs_source",
            field="advertised_offers", quote="", reference=f"observation:{oid}:advertised_offers"))
    # Raw positive clauses/tags can satisfy an accepted property requirement
    # even when normalization lacks that field. Missing normalization alone is
    # not a reason to discard coherent original-source evidence.
    raw_permissions = {
        F.PRIVATE_BATHROOM_REQUIRED: r"独立卫生间|独享浴室|独卫|private bathroom|ensuite|en-suite",
        F.LANDLORD_RESIDENT_ACCEPTED: r"(?:无|没有)(?:屋主|房东)(?:同住)?|(?:屋主|房东)不(?:居)?住|no (?:live[- ]in )?(?:landlord|owner)",
        F.COOKING_REQUIRED: r"(?:可(?:以)?|能|允许)(?:正常)?(?:小煮|煮饭|做饭|煮)|cooking (?:is )?allowed|can cook",
    }
    positive_fields = set()
    for user_field, pattern in raw_permissions.items():
        pref = prefs.get(user_field)
        fact_required = (user_field == F.COOKING_REQUIRED and answers.get("cooking") in {"normal", "light"}
            or user_field == F.LANDLORD_RESIDENT_ACCEPTED and answers.get("landlord_resident") == "refuse_restriction")
        if pref is not None:
            if pref.value is not False if user_field == F.LANDLORD_RESIDENT_ACCEPTED else pref.value is not True:
                continue
        elif not fact_required:
            continue
        for field, source in sources:
            for match in re.finditer(pattern, source, re.IGNORECASE):
                if not _asserted_source_clause(source, match.start(), match.end()):
                    continue
                prefix = source[max(0, match.start()-8):match.start()]
                if re.search(r"(?:不是|并非|不|没有|not|no)\s*$", prefix, re.IGNORECASE):
                    continue
                if user_field == F.COOKING_REQUIRED and "小煮" in match.group():
                    from api.domain.cooking_need import (
                        CookingMinimum,
                        effective_cooking_minimum,
                    )
                    if effective_cooking_minimum(state) != CookingMinimum.LIGHT and not (pref is None and answers.get("cooking") == "light"):
                        continue
                positive_fields.add(user_field)
                add({F.PRIVATE_BATHROOM_REQUIRED: "private_bathroom", F.LANDLORD_RESIDENT_ACCEPTED: "landlord_resident", F.COOKING_REQUIRED: "cooking"}[user_field],
                    field, source, match, outcome="pass", required=str(pref.value if pref is not None else user_field != F.LANDLORD_RESIDENT_ACCEPTED).lower(), user_field=user_field)
    for field, attribute in ((F.PRIVATE_BATHROOM_REQUIRED, "private_bathroom"),
                             (F.LANDLORD_RESIDENT_ACCEPTED, "landlord_resident"),
                             (F.COOKING_REQUIRED, "cooking_allowed")):
        pref = prefs.get(field)
        if pref is None or pref.strength != "hard" or (field != F.LANDLORD_RESIDENT_ACCEPTED and pref.value is not True):
            continue
        if field == F.LANDLORD_RESIDENT_ACCEPTED and pref.value is not False:
            continue
        if getattr(row, attribute, None) is None and field not in positive_fields and not any(c.user_field == field.value for c in conditions):
            conditions.append(RentalCondition(topic=attribute, outcome="needs_source", field=attribute,
                quote="", reference=f"observation:{oid}:{attribute}", user_field=field.value))
    if F.COOKING_REQUIRED not in prefs and answers.get("cooking") in {"normal", "light"}:
        actual = getattr(row, "cooking_allowed", None)
        if F.COOKING_REQUIRED not in positive_fields and not any(c.topic == "cooking" for c in conditions):
            conditions.append(RentalCondition(topic="cooking", outcome="pass" if actual is True else "conflict" if actual is False else "needs_source",
                field="cooking_allowed", quote="", reference=f"observation:{oid}:cooking_allowed", user_field=F.COOKING_REQUIRED.value))
    if F.LANDLORD_RESIDENT_ACCEPTED not in prefs and answers.get("landlord_resident") == "refuse_restriction":
        actual = getattr(row, "landlord_resident", None)
        if F.LANDLORD_RESIDENT_ACCEPTED not in positive_fields and not any(c.topic == "landlord_resident" for c in conditions):
            conditions.append(RentalCondition(topic="landlord_resident", outcome="pass" if actual is False else "conflict" if actual is True else "needs_source",
                field="landlord_resident", quote="", reference=f"observation:{oid}:landlord_resident", user_field=F.LANDLORD_RESIDENT_ACCEPTED.value))
    visitor_preference = prefs.get(F.POLICY_VISITORS)
    if visitor_preference is not None and str(visitor_preference.value).casefold() in {"required", "allowed", "允许访客"}:
        for field, source in sources:
            for match in literal_matches(r"(?:允许|可以带|可带)(?:访客|朋友)|visitors (?:are )?(?:allowed|welcome)|guests (?:are )?allowed", source):
                positive_fields.add(F.POLICY_VISITORS)
                add("visitors", field, source, match, outcome="pass", required="allowed", user_field=F.POLICY_VISITORS)
    from api.domain.rental_amenity_requirements import assess_accepted_amenities
    amenity_assessments = assess_accepted_amenities(row, state)
    for assessment in amenity_assessments:
        if assessment.hard:
            conditions.append(RentalCondition(topic='room_amenity', outcome=assessment.outcome,
                field=assessment.field, quote=assessment.quote, reference=assessment.reference,
                span=assessment.span, required_value=assessment.feature, user_field=F.AMENITIES.value,
                result_basis="source_predicate_match" if assessment.outcome == "pass" else "eligibility_clearance"))
    screening = getattr(row, "screening", None)
    for screened in (*getattr(screening, "decisions", ()), *getattr(row, "legacy_screening_unknowns", ())):
        kind = str(getattr(screened, "kind", ""))
        status = str(getattr(screened, "status", ""))
        if kind == "HARD" and status in {"UNKNOWN", "UNSUPPORTED"}:
            evidence = getattr(screened, "evidence", None)
            field = str(getattr(screened, "field", getattr(evidence, "field", "screening")))
            criterion_type = str(getattr(screened, "type", ""))
            if field in {"monthly_rent_sgd", "two_occupant_rent_sgd", "price_period"}:
                continue  # canonical party/period price, not an old screening result
            # Transit evidence is produced AFTER source admission. Requiring it
            # here would prevent the very route call that can establish it.
            if any(value in {"commute", "destination"} or value.startswith(("commute.", "destination."))
                   for value in (field, criterion_type)):
                continue
            if (amenity_assessments and (field == F.AMENITIES.value or criterion_type == F.AMENITIES.value)
                    and not any(a.feature == 'unsupported_amenity_component' for a in amenity_assessments)):
                # The shared source-facet assessments replace only THIS exact
                # amenities criterion. Unrelated unsupported constraints survive.
                continue
            linked_requirement = {
                "cooking_allowed": (F.COOKING_REQUIRED, "cooking"),
                "landlord_resident": (F.LANDLORD_RESIDENT_ACCEPTED, "landlord_resident"),
                "private_bathroom": (F.PRIVATE_BATHROOM_REQUIRED, "private_bathroom"),
                "policy.visitors": (F.POLICY_VISITORS, "visitors"),
            }.get(field)
            if linked_requirement is not None and not multiple:
                user_field, topic = linked_requirement
                same_condition = [c for c in conditions if c.user_field == user_field.value or c.topic == topic]
                if (user_field in positive_fields and any(c.outcome == "pass" for c in same_condition)
                        and not any(c.outcome in {"needs_source", "conflict"} for c in same_condition)):
                    continue
            conditions.append(RentalCondition(topic="required_source_evidence", outcome="needs_source", field=field,
                quote="", reference=f"observation:{oid}:{field}"))
    # Normalized screening evidence is retained without inventing raw quotes.
    # This protects pure consumers as well as the already-screened search path.
    for user_field, attribute, desired in (
        (F.PRIVATE_BATHROOM_REQUIRED, "private_bathroom", True),
        (F.LANDLORD_RESIDENT_ACCEPTED, "landlord_resident", False),
        (F.COOKING_REQUIRED, "cooking_allowed", True),
    ):
        pref = prefs.get(user_field)
        actual = getattr(row, attribute, None)
        if pref is not None and pref.strength == "hard" and pref.value is desired and actual is not None and actual is not desired:
            raw = " ".join(text for _, text in sources)
            contradicted = ((attribute == "cooking_allowed" and re.search(r"(?<!不)(?:可(?:以)?|允许|能)(?:小煮|煮饭|做饭)|cooking (?:is )?allowed", raw, re.IGNORECASE))
                or (attribute == "landlord_resident" and re.search(r"(?:无|没有)(?:屋主|房东)(?:同住|住)|(?:屋主|房东)不住|no (?:landlord|owner)", raw, re.IGNORECASE))
                or (attribute == "private_bathroom" and re.search(r"独立卫生间|独卫|private bathroom|ensuite", raw, re.IGNORECASE)))
            if not multiple and not contradicted:
                conditions.append(RentalCondition(topic=attribute, outcome="conflict", field=attribute,
                    quote="", reference=f"observation:{oid}:{attribute}", user_field=user_field.value))
            else:
                conditions.append(RentalCondition(topic=attribute, outcome="needs_source", field=attribute,
                    quote="", reference=f"observation:{oid}:{attribute}", user_field=user_field.value))
    cap = prefs.get(F.TWO_OCCUPANT_BUDGET) if party_size == 2 else None
    cap = cap or prefs.get(F.BUDGET_MAX_MONTHLY_SGD)
    if cap is not None and cap.strength == "hard" and decision.comparable_monthly_total is not None and decision.comparable_monthly_total > Decimal(str(cap.value)):
        conditions.append(RentalCondition(topic="monthly_budget", outcome="conflict", field="monthly_rent_sgd",
            quote="", reference=f"observation:{oid}:monthly_rent_sgd", user_field=cap.field.value))
    # Fail closed on an explicit household restriction that the typed rules
    # have not classified. Unknown wording is source work, not absence of rules.
    restriction_marker = re.compile(r"仅|只(?:能|限|招|收|租|可)|限(?:租|招)?|必须|须|需要|禁止|禁(?:煮|烟|养|带|访|炒)|谢绝|不得|不(?:可以|能|可|接受|租|带|准|许)|\b(?:only|no|must|prohibited|forbidden|not allowed|live[- ]in|owner[- ]occupied)\b", re.IGNORECASE)
    household_concept = re.compile(r"(?:男|女)(?:生|性|士)|华人|中国(?:人|公民)|学生|准证|签证|租客|夫妻|夫妇|情侣|入住|同住|屋主|房东|煮|炒|做饭|烹饪|吸烟|抽烟|禁烟|宠物|访客|朋友|带人|[一二两12]人|\b(?:female|male|women|men|ladies|chinese|students?|permits?|visa|couples?|occupants?|tenants?|landlord|owner|cooking|cook|smoking|smokers?|visitors?|guests?|pets?)\b", re.IGNORECASE)
    for field, source in sources:
        for clause_match in re.finditer(r"(?:[^，,。；;！!？?\n]|(?<=\d),(?=\d{3}(?:\D|$)))+", source):
            clause = clause_match.group()
            if not _asserted_source_clause(source, clause_match.start(), clause_match.end()):
                continue
            if not restriction_marker.search(clause) or not household_concept.search(clause):
                continue
            if re.search(r"假设|如果|比如|例如|是否|[?？]|\b(?:if|suppose|example|whether)\b", clause, re.IGNORECASE):
                continue
            if re.search(r"不限(?:性别|男女|男生|女生)|男女不限|男女均可|(?:无|没有)(?:屋主|房东)(?:同住|住)|(?:屋主|房东)不住|(?:不是|并非|不再|取消).*(?:只|限|禁止)|\bno (?:cooking|visitors?) (?:restrictions?|limitations?)\b|\bnot (?:male|female)(?: tenants?)? only\b|\bno (?:landlord|owner)\b|\bwithout (?:a |the )?(?:live[- ]in )?(?:landlord|owner)\b", clause, re.IGNORECASE):
                continue
            residual = list(clause)
            for condition in conditions:
                if condition.field != field or condition.span is None:
                    continue
                left, right = max(clause_match.start(), condition.span[0]), min(clause_match.end(), condition.span[1])
                if left < right:
                    residual[left-clause_match.start():right-clause_match.start()] = ' ' * (right-left)
            remaining = ''.join(residual)
            # The landlord acting as advertiser is not a household rule. Cover
            # only that role/process atom; mixed tenant rules remain visible.
            remaining = re.sub(r"(?:屋主|房东)(?:直招租|直租|直招|直接(?:招租|出租)|招租)", ' ', remaining)
            # Communication has its own local object. Never let the presence
            # of 联系 waive another tenancy/permit restriction in this clause.
            for process in (
                r"(?:只|仅)(?:跟|与|和)(?:当事人|本人)(?:协商|联系|联络|商谈)",
                r"(?:谢绝|不接受|拒绝)(?:男|女)(?:生|性|士)?(?:咨询|询问|联络|联系)",
                r"(?:请|欢迎|有兴趣)?(?:微信|whatsapp|电话)?(?:联系|联络|咨询)(?:请?微信)?",
            ):
                remaining = re.sub(process, ' ', remaining, flags=re.IGNORECASE)
            if not restriction_marker.search(remaining) or not household_concept.search(remaining):
                continue
            conditions.append(RentalCondition(topic="unclassified_condition", outcome="needs_source", field=field,
                quote=clause, span=clause_match.span(), reference=f"observation:{oid}:{field}"))
    for field, source, (start, end) in targeted_descriptors:
        residual = list(source[start:end])
        for condition in conditions:
            if condition.field != field or condition.span is None:
                continue
            left, right = max(start, condition.span[0]), min(end, condition.span[1])
            if left < right:
                residual[left-start:right-start] = ' ' * (right-left)
        # Counts, copula and possession glue alone are not a novel condition.
        rest = re.sub(r"(?:[一二两三四五六七八九十0-9]+(?:个|位|名)?|的|是|为|\s)+", '', ''.join(residual))
        if rest:
            conditions.append(RentalCondition(topic='unclassified_condition', outcome='needs_source', field=field,
                quote=source[start:end], span=(start, end), reference=f'observation:{oid}:{field}'))
    # Deduplicate same evidence/outcome without losing original source spans.
    unique = {(c.topic, c.outcome, c.reference, c.span, c.required_value): c for c in conditions}
    return tuple(unique.values())


def _source_snapshot(snapshot, facts, listing_type):
    """Supplement missing projections; conflicting advertised facts stay ambiguous.

    Provenance retains the exact source span and observation identity. No ORM
    assignment or observation rewrite occurs here.
    """
    if listing_type != "room" or facts.monthly_status == "conflict":
        return snapshot
    from api.domain.advertised_offers import unique_offer_price
    offers = facts.advertised_offers
    values = {}
    if offers:
        limits = {o.occupant_limit for o in offers if o.occupant_limit is not None}
        if len(limits) == 1:
            values["max_occupants"] = next(iter(limits))
            values["two_occupants_allowed"] = values["max_occupants"] >= 2
        if any(o.occupants == 2 for o in offers) and not limits:
            values["two_occupants_allowed"] = True
        two_price = unique_offer_price(offers, 2)
        if two_price is not None:
            values["two_occupant_rent_sgd"] = two_price
        elif len({o.monthly_total for o in offers if o.occupants == 2 and o.monthly_total is not None}) > 1:
            values["two_occupant_rent_sgd"] = None
        generic = unique_offer_price(offers, None)
        single = unique_offer_price(offers, 1)
        if generic is not None or single is not None:
            values["monthly_rent_sgd"] = None if generic is not None and single is not None and generic != single else generic if generic is not None else single
    evidence = dict(snapshot.evidence)
    for field, value in values.items():
        old = evidence[field]
        conflict = value is None or old.field_status == FieldStatus.AMBIGUOUS or (
            old.field_status == FieldStatus.PRESENT and old.normalized_value != value)
        evidence[field] = ScreeningEvidence(
            field=field, normalized_value=None if conflict else value, authority="source_filter",
            field_status=FieldStatus.AMBIGUOUS if conflict else FieldStatus.PRESENT,
            normalization_provenance_reference=f"observation:{snapshot.observation_id}:advertised_offer.v2:" +
                " | ".join(o.text + (f" [period_context:{o.period_context}]" if o.period_context else "") for o in offers),
        )
    return snapshot.model_copy(update={"evidence": evidence})



def _source_screening(screening, facts, requested_mode=None):
    decisions = []
    for old in screening.decisions:
        passed = None
        value = None
        field = old.evidence.field
        explanation = None
        if old.type == "rental.privacy":
            field = "rental.privacy"
            value = facts.privacy if facts.privacy != "unknown" else None
            passed = (value == old.target or old.target == "any") if value else None
            explanation = (
                "房源的租住对象与要求一致。"
                if passed
                else "房源的租住对象不符合要求。"
                if passed is False
                else "房源尚未说明是否独享卧室。"
            )
        elif old.type == "lease.term":
            requested = months(str(old.target))
            field = "lease.term"
            if requested and facts.short_only and max(requested) >= 6:
                passed, value = False, "仅短租"
            elif requested and (
                facts.flexible_lease or set(requested) & set(facts.lease_months)
            ):
                passed, value = True, str(old.target)
            explanation = (
                "房源说明支持所需租期。"
                if passed
                else "房源明确仅支持短租。"
                if passed is False
                else "房源的可租期限还需要核实；你的租期已记录。"
            )
        if explanation is None:
            decisions.append(old)
            continue
        status = (
            D.UNKNOWN
            if passed is None
            else (D.HARD_PASS if old.kind.value == "HARD" else D.SOFT_MATCH)
            if passed
            else (D.HARD_FAIL if old.kind.value == "HARD" else D.SOFT_MISS)
        )
        decisions.append(
            old.model_copy(
                update={
                    "status": status,
                    "operator": "EVIDENCE_MATCH",
                    "rule_id": "advisor.evidence.v1",
                    "reason_code": ReasonCode.MISSING_VALID_EVIDENCE
                    if passed is None
                    else ReasonCode.SATISFIED
                    if passed
                    else ReasonCode.NOT_SATISFIED,
                    "evidence": ScreeningEvidence(
                        field=field,
                        field_status=FieldStatus.MISSING
                        if value is None
                        else FieldStatus.PRESENT,
                        normalized_value=value,
                        normalization_provenance_reference=f"observation:{screening.observation_id}",
                    ),
                    "explanation": explanation,
                }
            )
        )
    scope = facts.source_scope
    expected = {"shared": "room", "whole_unit": "whole_unit"}.get(requested_mode)
    if expected and scope.value != "unknown":
        conflict = scope.value == "conflict"
        passed = scope.value == expected
        decisions.append(CriterionDecision(
            criterion_id="preference:rental_mode", kind="HARD", type="source_rental_scope",
            operator="EVIDENCE_MATCH", target=expected,
            status=D.UNKNOWN if conflict else D.HARD_PASS if passed else D.HARD_FAIL,
            rule_id="advisor.source_rental_scope.v1", rule_set_version=screening.rule_set_version,
            listing_id=screening.listing_id, observation_id=screening.observation_id,
            evidence=ScreeningEvidence(field="rental_mode",
                field_status=FieldStatus.AMBIGUOUS if conflict else FieldStatus.PRESENT,
                normalized_value=None if conflict else scope.value,
                normalization_provenance_reference=f"observation:{screening.observation_id}:source_details.category"),
            reason_code=ReasonCode.MISSING_VALID_EVIDENCE if conflict else
                ReasonCode.SATISFIED if passed else ReasonCode.NOT_SATISFIED,
            explanation="来源分类互相冲突，租住对象须复核。" if conflict else
                "来源明确分类与租住对象一致。" if passed else
                "来源明确分类与所需整租/房间对象不符；旧库存标签不能覆盖该证据。"))
    hard = [d.status for d in decisions if d.kind.value == "HARD"]
    outcome = (
        HardOutcome.HARD_FAIL
        if D.HARD_FAIL in hard
        else HardOutcome.UNKNOWN
        if any(s in {D.UNKNOWN, D.UNSUPPORTED} for s in hard)
        else HardOutcome.HARD_PASS
        if hard
        else HardOutcome.NO_HARD_CRITERIA
    )
    soft = [d.status for d in decisions if d.kind.value == "SOFT"]
    return screening.model_copy(
        update={
            "decisions": tuple(decisions),
            "overall_hard_outcome": outcome,
            "soft_summary": SoftSummary(
                match_count=soft.count(D.SOFT_MATCH),
                miss_count=soft.count(D.SOFT_MISS),
                unknown_count=soft.count(D.UNKNOWN),
                unsupported_count=soft.count(D.UNSUPPORTED),
            ),
        }
    )


def _two_person_policy(screening, snapshot, listing_type, criteria):
    """Screen room permission and price separately from capacity and base rent."""
    if listing_type != "room":
        return screening
    requested = [
        criterion
        for criterion in criteria
        if criterion.type == CriterionType.MIN_MAX_OCCUPANTS
        and int(criterion.target) >= 2
    ]
    if not requested:
        return screening
    evidence = snapshot.evidence["two_occupants_allowed"]
    allowed = (
        evidence.normalized_value
        if evidence.field_status == FieldStatus.PRESENT
        else None
    )

    def status_for(kind, occupants):
        if occupants != 2 or allowed is None:
            return D.UNKNOWN
        if kind == CriterionKind.HARD:
            return D.HARD_PASS if allowed else D.HARD_FAIL
        return D.SOFT_MATCH if allowed else D.SOFT_MISS

    decisions = []
    for old in screening.decisions:
        if old.type == CriterionType.MIN_MAX_OCCUPANTS and old.target == 2 and allowed is not None and old.evidence.field_status == FieldStatus.MISSING:
            decisions.append(old.model_copy(update={
                "status": status_for(old.kind, 2), "evidence": evidence,
                "reason_code": ReasonCode.SATISFIED if allowed else ReasonCode.NOT_SATISFIED,
                "explanation": "广告明确双人入住政策；不将可住两人改写为已知最大容量。",
            }))
            continue
        decisions.append(old) # Price outcomes are projected by the shared assessment, never rewritten here.
    decision = tuple(
        CriterionDecision(
            criterion_id=f"{criterion.criterion_id}:two_occupants_allowed",
            kind=criterion.kind,
            type="two_occupants_allowed",
            operator="IS_TRUE",
            target=True,
            status=status_for(criterion.kind, int(criterion.target)),
            rule_id="advisor.room_two_occupant_policy.v1",
            rule_set_version=screening.rule_set_version,
            listing_id=screening.listing_id,
            observation_id=screening.observation_id,
            evidence=evidence,
            reason_code=(
                ReasonCode.MISSING_VALID_EVIDENCE
                if int(criterion.target) != 2
                else ReasonCode.SATISFIED
                if allowed is True
                else ReasonCode.NOT_SATISFIED
                if allowed is False
                else ReasonCode.MISSING_VALID_EVIDENCE
            ),
            explanation=(
                "房源只记录了双人政策，更多人数的入住许可仍需核实。"
                if int(criterion.target) != 2
                else "房源明确接受两人入住。"
                if allowed is True
                else "房源明确不接受两人入住。"
                if allowed is False
                else "房源尚未确认是否接受两人入住。"
            ),
        )
        for criterion in requested
    )
    decisions = (*decisions, *decision)
    hard = [item.status for item in decisions if item.kind == CriterionKind.HARD]
    outcome = (
        HardOutcome.HARD_FAIL
        if D.HARD_FAIL in hard
        else HardOutcome.UNKNOWN
        if any(item in {D.UNKNOWN, D.UNSUPPORTED} for item in hard)
        else HardOutcome.HARD_PASS
        if hard
        else HardOutcome.NO_HARD_CRITERIA
    )
    soft = [item.status for item in decisions if item.kind == CriterionKind.SOFT]
    return screening.model_copy(
        update={
            "decisions": decisions,
            "overall_hard_outcome": outcome,
            "soft_summary": SoftSummary(
                match_count=soft.count(D.SOFT_MATCH),
                miss_count=soft.count(D.SOFT_MISS),
                unknown_count=soft.count(D.UNKNOWN),
                unsupported_count=soft.count(D.UNSUPPORTED),
            ),
        }
    )


def _route_screening(screening, raw, context):
    """Only the producer consumes typed already-fenced route observations."""
    from api.domain.preferences import PreferenceField as F
    route = raw.validated_route_evidence
    pref = next((v for v in context.state.values if v.field == F.COMMUTE_MAX_MINUTES), None)
    if route is None or pref is None or not route.applies(raw, context, datetime.now(UTC)):
        return screening
    from api.domain.candidate_evaluation import _compare
    passed = route.status == "available" and route.total_seconds is not None and _compare(
        F.COMMUTE_MAX_MINUTES, pref.value, route.total_seconds / 60)
    hard = pref.strength.value == "hard"
    unknown = route.basis == "assumed_reference" or (route.basis == "estimate" and hard)
    status = D.UNKNOWN if unknown else (D.HARD_PASS if passed else D.HARD_FAIL) if hard else (D.SOFT_MATCH if passed else D.SOFT_MISS)
    item = CriterionDecision(criterion_id="preference:" + F.COMMUTE_MAX_MINUTES.value,
        kind=CriterionKind.HARD if hard else CriterionKind.SOFT, type=F.COMMUTE_MAX_MINUTES.value,
        operator="LESS_THAN_OR_EQUAL", target=pref.value, status=status,
        rule_id="advisor.route-threshold.v1" if route.basis == "explicit" else "advisor.route-estimate.v1",
        rule_set_version=screening.rule_set_version, listing_id=raw.listing_id, observation_id=raw.observation_id,
        evidence=ScreeningEvidence(field=F.COMMUTE_MAX_MINUTES.value,
            normalized_value=route.total_seconds / 60 if route.total_seconds is not None else "no_route",
            field_status=FieldStatus.PRESENT, normalization_provenance_reference="private-route:" + route.route_id,
            authority="current_party" if route.expires_at is not None and context.owner_id is not None
                and context.task_id is not None else "source_filter"),
        reason_code=ReasonCode.MISSING_VALID_EVIDENCE if unknown else ReasonCode.SATISFIED if passed else ReasonCode.NOT_SATISFIED,
        explanation=_route_comparison_explanation(route, unknown=unknown, passed=passed))
    # Aggregate statuses are recomputed by screening_for_assessment below.
    return screening.model_copy(update={"decisions": tuple(d for d in screening.decisions
        if d.criterion_id != item.criterion_id) + (item,)})


def _route_comparison_explanation(route, *, unknown, passed):
    minutes = route.total_seconds / 60 if route.total_seconds is not None else None
    amount = f"约{minutes:g}分钟" if minutes is not None else "无可用路线"
    if route.basis == "assumed_reference":
        return f"终点仅为参考点，参考行程{amount}；不能视为实际目的地通勤条件已满足。"
    if route.basis == "estimate":
        sample = f"{route.option_count}个可用方案的中位数" if route.statistic == "median" and route.option_count > 1 else "单方案参考"
        comparison = "尚未验证通勤硬条件" if unknown else "在期望范围内" if passed else "超过期望范围"
        return f"{sample}{amount}；{comparison}，非实时或所有时段保证。"
    scope = "已验证同一出发场景" if route.owner_id is not None and route.task_id is not None and route.expires_at is not None else "来源路线参考场景"
    return f"按{scope}的路线{amount}与当前通勤条件比较；非实时或所有时段保证。"


def _legacy_requirement_is_current(criterion, state, current_criteria=()):
    """Typed field ownership only, never text/intent extraction or new needs.

    Explicit current query criteria can own intrinsic source gates. A legacy
    row cannot create a requirement just by retaining UNKNOWN/HARD metadata.
    Canonical type takes precedence over a contradictory legacy evidence.field.
    """
    from api.domain.candidate_evaluation import FIELD_MAP, REQUIREMENT_BOOLEANS
    from api.domain.preferences import PreferenceField as F
    from api.domain.screening import SUPPORTED_RULES
    def field_key(item):
        kind = str(getattr(item, "type", ""))
        rule = SUPPORTED_RULES.get(kind)
        return rule[0] if rule else kind or str(getattr(item, "field", ""))
    # Incomplete historical observations have no executable target/type to
    # promote. Retain their conservative source-work gate, never a positive
    # predicate. Complete typed criteria, by contrast, need current ownership.
    if isinstance(criterion, LegacyScreeningUnknown):
        return True
    key = field_key(criterion)
    if any(field_key(item) == key for item in current_criteria):
        return True
    aliases = {F.FURNISHING: "furnished_status", F.PROPERTY_TYPE: "property_type",
        F.MOVE_IN_DATE_RANGE: "availability_date", F.POLICY_COOKING: "cooking_allowed"}
    for pref in state.values:
        if pref.strength == "flexible":
            continue
        if ((pref.field in REQUIREMENT_BOOLEANS and pref.value is False)
                or (pref.field == F.LANDLORD_RESIDENT_ACCEPTED and pref.value is True)
                or (pref.field == F.POLICY_VISITORS and str(pref.value).casefold() in {"not_required", "flexible", "no_visitors"})):
            continue
        keys = {pref.field.value, aliases.get(pref.field, FIELD_MAP.get(pref.field, pref.field.value))}
        if pref.field == F.TWO_OCCUPANTS_REQUIRED:
            keys.add("max_occupants")
        if key in keys:
            return True
    return False

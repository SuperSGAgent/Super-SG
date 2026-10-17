"""Batched observation reads and deterministic advisor screening."""

from __future__ import annotations

from sqlalchemy import select

from api.domain.normalization import FieldStatus
from api.domain.rental_candidate_evidence import inspect_candidate, months
from api.domain.screening import (
    CriterionDecision,
    HardOutcome,
    ReasonCode,
    ScreeningEvidence,
    SoftSummary,
)
from api.domain.screening import DecisionStatus as D
from api.persistence.models import ListingObservation


def load_candidate_evidence(session, documents):
    if not documents:
        return {}
    rows = session.scalars(
        select(ListingObservation).where(
            ListingObservation.id.in_([d.observation_id for d in documents])
        )
    ).all()
    observations = {r.id: r for r in rows}
    result = {}
    for doc in documents:
        row = observations.get(doc.observation_id)
        result[doc.listing_id] = inspect_candidate(
            title=doc.title,
            description=doc.description,
            listing_type=doc.listing_type,
            metadata=(row.normalization_metadata or {}) if row else {},
            lease_term=row.lease_term if row else None,
        )
    return result


def evidence_screening(screening, facts):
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
        elif (
            old.type == "maximum_monthly_rent_sgd"
            and facts.monthly_status != "verified"
        ):
            field = "monthly_rent_sgd"
            explanation = "计价周期未核实，不能用该价格判断月租预算。"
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
    if facts.monthly_status != "verified":
        decisions.append(
            CriterionDecision(
                criterion_id="advisor:monthly_price",
                kind="HARD",
                type="price_period",
                operator="EVIDENCE_MATCH",
                target="month",
                status=D.UNKNOWN,
                rule_id="advisor.monthly_price.v1",
                rule_set_version=screening.rule_set_version,
                listing_id=screening.listing_id,
                observation_id=screening.observation_id,
                evidence=ScreeningEvidence(
                    field="price_period",
                    field_status=FieldStatus.AMBIGUOUS,
                    normalization_provenance_reference=f"observation:{screening.observation_id}",
                ),
                reason_code=ReasonCode.MISSING_VALID_EVIDENCE,
                explanation="价格包含日租/小时/过夜计价，月租尚未核实。"
                if facts.monthly_status == "conflict"
                else "房源没有明确月租计价依据。",
            )
        )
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


def advisor_rank_key(item, request, facts=None):
    location_miss = bool(request.soft_locations) and not any(
        r.code == "SOFT_LOCATION_MATCHED" for r in item.match_reasons
    )
    soft_misses = item.screening.soft_summary.miss_count
    alternative = location_miss or soft_misses > 0
    price = (
        item.document.monthly_rent_sgd
        if request.priority == "price" and item.eligibility.value == "eligible"
        else 0
    )
    # No route or comfort advantage without comparable verified evidence.
    return (
        item.eligibility.value != "eligible",
        alternative,
        price or 0,
        -item.screening.soft_summary.match_count,
        {"verified": 0, "unknown": 1, "conflict": 2}.get(facts.monthly_status, 1)
        if facts is not None
        else 0,
        -(
            item.document.source_updated_at.timestamp()
            if item.document.source_updated_at
            else 0
        ),
        str(item.document.listing_id),
    )

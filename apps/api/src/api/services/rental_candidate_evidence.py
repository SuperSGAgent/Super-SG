"""Batched observation reads and deterministic advisor screening."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select

from api.domain.advertised_offers import unique_offer_price
from api.domain.normalization import FieldStatus
from api.domain.rental_candidate_evidence import inspect_candidate, months
from api.domain.screening import (
    CriterionDecision,
    CriterionKind,
    CriterionType,
    HardOutcome,
    ReasonCode,
    ScreeningEvidence,
    SoftSummary,
)
from api.domain.screening import DecisionStatus as D
from api.persistence.models import ListingObservation


def advertised_snapshot(snapshot, facts, listing_type):
    """Supplement missing projections; conflicting advertised facts stay ambiguous.

    Provenance retains the exact source span and observation identity. No ORM
    assignment or observation rewrite occurs here.
    """
    if listing_type != "room" or facts.monthly_status == "conflict":
        return snapshot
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
            field=field, normalized_value=None if conflict else value,
            field_status=FieldStatus.AMBIGUOUS if conflict else FieldStatus.PRESENT,
            normalization_provenance_reference=f"observation:{snapshot.observation_id}:advertised_offer.v1:" +
                " | ".join(o.text for o in offers),
        )
    return snapshot.model_copy(update={"evidence": evidence})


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
        ).model_copy(update={"observed_at": row.observed_at if row else None})
    return result


def evidence_screening(screening, facts, requested_mode=None):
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


def advisor_rank_key(item, request, facts=None):
    location_miss = bool(request.soft_locations) and not any(
        r.code == "SOFT_LOCATION_MATCHED" for r in item.match_reasons
    )
    soft_misses = item.screening.soft_summary.miss_count
    alternative = location_miss or soft_misses > 0
    if request.preference_importance:
        from api.domain.advisor_ranking import WEIGHTS, preference_field
        from api.domain.preferences import PreferenceField as F

        by_field = {}
        for decision in item.screening.decisions:
            field = preference_field(decision.criterion_id)
            if field is not None:
                by_field.setdefault(field, []).append(decision.status)
        utility = sum(
            WEIGHTS[request.preference_importance.get(field, "important")]
            for field, statuses in by_field.items()
            if all(status in {D.HARD_PASS, D.SOFT_MATCH} for status in statuses)
        )
        if any(
            r.code in {"LOCATION_MATCHED", "SOFT_LOCATION_MATCHED"}
            for r in item.match_reasons
        ):
            utility += WEIGHTS[
                request.preference_importance.get(F.LOCATION_AREA, "important")
            ]
        unknown = any(
            d.status in {D.UNKNOWN, D.UNSUPPORTED} for d in item.screening.decisions
        )
        tier = 2 if unknown else 1 if alternative else 0
        return (
            tier,
            -utility,
            (item.document.monthly_rent_sgd or 0)
            if request.priority == "price"
            and facts
            and facts.monthly_status == "verified"
            else 0,
            not any(r.code == "DESTINATION_COARSE_HINT" for r in item.match_reasons),
            -(
                item.document.source_updated_at.timestamp()
                if item.document.source_updated_at
                else 0
            ),
            str(item.document.listing_id),
        )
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
        not any(r.code == "DESTINATION_COARSE_HINT" for r in item.match_reasons)
        if request.destination_anchors
        else False,
        -(
            item.document.source_updated_at.timestamp()
            if item.document.source_updated_at
            else 0
        ),
        str(item.document.listing_id),
    )


def two_person_room_policy(screening, snapshot, listing_type, criteria):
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
    exact_two_person_request = all(int(item.target) == 2 for item in requested)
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

    price_evidence = (
        snapshot.evidence.get("two_occupant_rent_sgd")
        if exact_two_person_request
        else ScreeningEvidence(
            field="monthly_rent_for_requested_occupants_sgd",
            field_status=FieldStatus.MISSING,
            normalization_provenance_reference=f"observation:{screening.observation_id}",
        )
    )
    decisions = []
    for old in screening.decisions:
        if old.type == CriterionType.MIN_MAX_OCCUPANTS and old.target == 2 and allowed is not None and old.evidence.field_status == FieldStatus.MISSING:
            decisions.append(old.model_copy(update={
                "status": status_for(old.kind, 2), "evidence": evidence,
                "reason_code": ReasonCode.SATISFIED if allowed else ReasonCode.NOT_SATISFIED,
                "explanation": "广告明确双人入住政策；不将可住两人改写为已知最大容量。",
            }))
            continue
        if (
            old.type == "price_period"
            and exact_two_person_request
            and price_evidence is not None
            and price_evidence.field_status == FieldStatus.PRESENT
        ):
            decisions.append(
                old.model_copy(
                    update={
                        "status": D.HARD_PASS,
                        "rule_id": "advisor.room_two_occupant_price_period.v1",
                        "reason_code": ReasonCode.SATISFIED,
                        "evidence": price_evidence,
                        "explanation": "房源已明确两人入住的月租计价。",
                    }
                )
            )
            continue
        if old.type != CriterionType.MAX_MONTHLY_RENT_SGD:
            decisions.append(old)
            continue
        price = (
            price_evidence.normalized_value
            if price_evidence is not None
            and price_evidence.field_status == FieldStatus.PRESENT
            else None
        )
        within_budget = price is not None and price <= Decimal(str(old.target))
        if price is None:
            status = D.UNKNOWN
            explanation = (
                "超过两人入住的月租尚未核实，不能用双人或基础月租判断预算。"
                if not exact_two_person_request
                else "房源尚未确认两人入住的月租，不能用单人或基础月租判断预算。"
            )
        elif within_budget:
            status = D.HARD_PASS if old.kind == CriterionKind.HARD else D.SOFT_MATCH
            explanation = f"两人月租 S${price} 不超过预算 S${old.target}。"
        else:
            status = D.HARD_FAIL if old.kind == CriterionKind.HARD else D.SOFT_MISS
            explanation = f"两人月租 S${price} 超过预算 S${old.target}。"
        decisions.append(
            old.model_copy(
                update={
                    "status": status,
                    "rule_id": "advisor.room_two_occupant_price.v1",
                    "reason_code": (
                        ReasonCode.MISSING_VALID_EVIDENCE
                        if price is None
                        else ReasonCode.SATISFIED
                        if within_budget
                        else ReasonCode.NOT_SATISFIED
                    ),
                    "evidence": price_evidence
                    if price_evidence is not None
                    else ScreeningEvidence(
                        field="two_occupant_rent_sgd",
                        field_status=FieldStatus.MISSING,
                        normalization_provenance_reference=f"observation:{screening.observation_id}",
                    ),
                    "explanation": explanation,
                }
            )
        )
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


def _verified_projection_price(
    document, field: str, *, allow_missing_status: bool = False
) -> Decimal | None:
    price = getattr(document, field, None)
    statuses = document.field_statuses or {}
    raw_status = statuses.get(field)
    accepted_status = (
        isinstance(raw_status, dict) and raw_status.get("status") == FieldStatus.PRESENT
    ) or (allow_missing_status and field not in statuses)
    if (
        accepted_status
        and isinstance(price, Decimal)
        and price.is_finite()
        and price >= 0
    ):
        return price
    return None


def verified_two_occupant_monthly_price(document) -> Decimal | None:
    """A separate, explicitly normalized monthly price for two room occupants."""
    return _verified_projection_price(document, "two_occupant_rent_sgd")


def verified_advisor_monthly_price(document, request, facts) -> Decimal | None:
    """Return the price applicable to this party only when its unit is known."""
    occupant_criteria = [
        criterion
        for criterion in request.criteria
        if criterion.type == CriterionType.MIN_MAX_OCCUPANTS
        and int(criterion.target) >= 2
    ]
    exact_two_person_room = (
        document.listing_type == "room"
        and bool(occupant_criteria)
        and all(int(criterion.target) == 2 for criterion in occupant_criteria)
    )
    if exact_two_person_room:
        if (document.field_statuses or {}).get("two_occupant_rent_sgd", {}).get("status") == FieldStatus.AMBIGUOUS:
            return None
        explicit = verified_two_occupant_monthly_price(document)
        if facts is not None and len({o.monthly_total for o in facts.advertised_offers if o.occupants == 2 and o.monthly_total is not None}) > 1:
            return None
        advertised = unique_offer_price(facts.advertised_offers, 2) if facts is not None and facts.monthly_status == "verified" else None
        return advertised if explicit is None else explicit if advertised in (None, explicit) else None
    if facts is None or facts.monthly_status != "verified":
        return None
    if (document.field_statuses or {}).get("monthly_rent_sgd", {}).get("status") == FieldStatus.AMBIGUOUS:
        return None
    # Pre-normalization observations can have an empty statuses map. Accept
    # that legacy projection only when the separate source evidence establishes
    # an explicit monthly period; an explicit AMBIGUOUS/MISSING status wins.
    explicit = _verified_projection_price(
        document, "monthly_rent_sgd", allow_missing_status=True
    )
    advertised = unique_offer_price(facts.advertised_offers, None)
    single = unique_offer_price(facts.advertised_offers, 1)
    if advertised is not None and single is not None and advertised != single:
        return None
    if advertised is None:
        advertised = single
    return advertised if explicit is None else explicit if advertised in (None, explicit) else None

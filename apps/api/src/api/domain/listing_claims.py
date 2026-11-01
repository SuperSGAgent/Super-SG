"""Advertisement comparisons are not current owner/availability verification.

Shared by adviser tool observations and recommendation presentation; does not
change canonical fields, screening outcomes or persisted DTO shapes.
"""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

FIELD_LABELS = {
    "monthly_rent_sgd": "月租预算",
    "bedrooms": "卧室数",
    "max_occupants": "入住人数",
    "furnished_status": "家具",
    "availability_date": "入住日期",
    "property_type": "房型",
    "lease.term": "租期",
    "rental.privacy": "房间隐私",
    "commute.max_minutes": "通勤",
    "transit.mrt": "地铁距离",
    "price_period": "月租计价",
    "landlord_resident": "屋主同住条件",
    "private_bathroom": "独立卫生间",
    "cooking_allowed": "做饭政策",
    "utilities_included": "包含水电",
    "two_occupants_allowed": "双人入住政策",
    "two_occupant_rent_sgd": "双人总月租",
    "policy.pets": "宠物要求",
    "policy.cooking": "做饭要求",
    "policy.visitors": "访客要求",
    "amenities": "居住设施",
}
FIELD_LABELS["rental_mode"] = "租住对象"


class ListingClaimAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    authority: Literal["advertisement_report"] = "advertisement_report"
    live_availability: Literal["not_checked"] = "not_checked"
    comparisons: tuple[str, ...] = ()
    unknowns: tuple[str, ...] = ()


def assess_listing_claims(listing, decision=None, *, source_only=False) -> ListingClaimAssessment:
    """Compare source-reported fields, preserving dynamic and policy gaps."""
    comparisons = []
    from api.domain.rental_decision import assessment_is_current, qualified_price_for
    decision = decision or getattr(listing, "candidate_assessment", None)
    current = assessment_is_current(decision, listing) and decision.assessment_context.scope == "personal"
    price = qualified_price_for(listing, decision=decision)
    unknowns = ["当前是否仍可租、能否按期入住，尚无房东或经纪的最新确认。"]
    from api.domain.rental_claim_projection import project_rental_claims

    projection = project_rental_claims(listing, decision)
    if source_only:
        # Source inspection has no current-user comparison authority. Do not
        # evaluate screening and then relabel its assertions as unknown facts.
        claims = projection.for_purpose("source_inspection")
        from api.domain.rental_claim_projection import SOURCE_INSPECTION_CONTEXT

        return ListingClaimAssessment(unknowns=tuple(dict.fromkeys((
            *SOURCE_INSPECTION_CONTEXT, *(claim.text for claim in claims),
        ))))
    comparisons.extend(projection.facts)
    unknowns.extend(text for _, text in projection.pending)
    # Generic/legacy screening may be shown as source data, never as current
    # personal suitability. Preserve separately owned route observations only.
    canonical = decision.screening_result.decisions if current else tuple(d for d in listing.screening.decisions if d.rule_id not in {"advisor.route-estimate.v1", "advisor.route-threshold.v1"})
    # A source string/rule_id is not a route capability. Only producer-bound
    # finite current owned evidence may support a current comparison claim.
    from api.domain.rental_decision import assessment_input
    derived_route = getattr(listing, "validated_route_evidence", None)
    context = getattr(decision, "assessment_context", None)
    route_current = bool(current and derived_route is not None and context is not None
        and context.owner_id is not None and context.task_id is not None
        and derived_route.expires_at is not None
        and derived_route.applies(assessment_input(listing), context, datetime.now(UTC)))
    routes = tuple(d for d in decision.screening_result.decisions
        if d.rule_id in {"advisor.route-estimate.v1", "advisor.route-threshold.v1"}) if route_current else ()
    for d in (*canonical, *routes):
        field = d.evidence.field
        label = FIELD_LABELS.get(field, "广告记录条件")
        if field in {"monthly_rent_sgd", "two_occupant_rent_sgd"} or d.type in {"maximum_monthly_rent_sgd", "maximum_two_occupant_monthly_rent_sgd"}:
            # Generic browsing/math is not a current household comparison.
            # Only the same domain-produced compatible price can support it.
            if price is None:
                unknowns.append("当前人数及房型适用的完整月租尚未核实，不能认定符合月租预算。")
                unknowns.append("月租计价依据仍待核实。")
            elif d.evidence.authority == "current_party" and d.status.value in {"HARD_PASS", "SOFT_MATCH"} and price.amount <= Decimal(str(d.target)):
                comparisons.append("当前人数适用的广告月租在预算范围内；最终报价及空房仍待核实。")
            continue
        # The typed observation ledger owns these predicates. Missing legacy
        # normalization is not another independent assessment of the same fact.
        if projection.owns_field(field):
            if projection.decision is None:
                unknowns.append(f"广告已记录{label}；与当前要求的适用性及最终条款仍需核对。")
            continue
        if d.rule_id in {"advisor.route-estimate.v1", "advisor.route-threshold.v1"}:
            minutes=d.evidence.normalized_value
            if isinstance(minutes,(int,float)):
                label=f"参考出行场景约{minutes:g}分钟；"
                if d.status.value in {"HARD_PASS","SOFT_MATCH"}:
                    comparisons.append(
                        "参考通勤估算在期望范围内（非实时保证）"
                        if d.rule_id == "advisor.route-estimate.v1"
                        else label+"在期望范围内，非实时或所有时段保证。"
                    )
                else:
                    unknowns.append(label+"不能视为满足通勤要求；其他时段仍待核实。")
            else:
                unknowns.append("该出行场景没有可用路线；其他时段或方式仍待核实。")
            continue
        if d.status.value in {"UNKNOWN", "UNSUPPORTED"}:
            unknowns.append("房源到目的地的完整通勤仍待核实。"
                if field == "commute.max_minutes" else label + "尚无可比较的明确资料。")
        elif d.status.value in {"HARD_PASS", "SOFT_MATCH"}:
            if field == "availability_date":
                unknowns.append(
                    f"广告标注可入住日期{d.evidence.normalized_value}通过目标{d.target}的字段比较；"
                    "只是历史资料的日期比较，不是当前空房或可按期交付确认。"
                )
            elif field in {"cooking_allowed", "policy.cooking"}:
                unknowns.append("广告记录可做饭，但具体方式、频率和时段是否符合你的要求仍待核实。")
            elif current:
                comparisons.append("广告资料中的" + label + "与比较条件相符")
            else:
                unknowns.append("广告记录" + label + "；与当前要求的适用性仍待核实。")
    if price is not None:
        price_fact = f"当前人数适用的广告月租 S${price.amount:g}；不是当前空房或最终报价确认。"
        budget_satisfied = current and any(d.type in {"maximum_monthly_rent_sgd", "maximum_two_occupant_monthly_rent_sgd"}
            and d.status.value in {"HARD_PASS", "SOFT_MATCH"} for d in decision.screening_result.decisions)
        if budget_satisfied:
            comparisons.insert(0, price_fact)
        else:
            unknowns.append(price_fact)  # known source data is not an earned criterion match
    elif listing.monthly_rent_sgd is not None:
        unknowns.append(f"广告记录价格 S${listing.monthly_rent_sgd:g}；当前人数、房型适用性及月租计价依据仍待核实。")
    return ListingClaimAssessment(comparisons=tuple(dict.fromkeys(comparisons)),
                                  unknowns=tuple(dict.fromkeys(unknowns)))

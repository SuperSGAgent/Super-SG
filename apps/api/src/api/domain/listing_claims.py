"""Advertisement comparisons are not current owner/availability verification.

Shared by adviser tool observations and recommendation presentation; does not
change canonical fields, screening outcomes or persisted DTO shapes.
"""
from __future__ import annotations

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


def assess_listing_claims(listing) -> ListingClaimAssessment:
    """Compare source-reported fields, preserving dynamic and policy gaps."""
    comparisons = []
    unknowns = ["当前是否仍可租、能否按期入住，尚无房东或经纪的最新确认。"]
    for d in listing.screening.decisions:
        field = d.evidence.field
        label = FIELD_LABELS.get(field, "广告记录条件")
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
            else:
                comparisons.append("广告资料中的" + label + "与比较条件相符")
    if listing.monthly_rent_sgd is not None:
        if listing.advisor_evidence and listing.advisor_evidence.monthly_status == "verified":
            comparisons.insert(0, f"广告月租 S${listing.monthly_rent_sgd:g}")
        else:
            unknowns.append(f"记录价格 S${listing.monthly_rent_sgd:g}，月租计价依据仍待核实。")
    return ListingClaimAssessment(comparisons=tuple(dict.fromkeys(comparisons)),
                                  unknowns=tuple(dict.fromkeys(unknowns)))

"""Disclose only evidenced soft misses from the canonical assessment."""
from api.domain.candidate_evaluation import FIELD_MAP
from api.domain.listing_claims import FIELD_LABELS


def compromise_text(decision, *, chinese=True, state=None):
    if decision.candidate_evaluation is None:
        return ""
    criteria = decision.candidate_evaluation.criteria
    missed = tuple(dict.fromkeys(c.criterion for c in criteria
        if c.severity == "soft" and c.result == "fail"
        and c.freshness == "current" and c.evidence_ref))
    if not missed:
        return ""
    from decimal import Decimal

    from api.domain.budget_value import target_budget
    from api.domain.preferences import PreferenceField as F
    target = target_budget(state) if state is not None else None
    prefix = ''
    if (target is not None and F.BUDGET_TARGET_MONTHLY_SGD in missed
            and decision.comparable_monthly_total is not None and decision.price_status == 'comparable'):
        amount = decision.comparable_monthly_total
        gap = amount - Decimal(str(target.value))
        prefix = (f'比你S${target.value:g}左右的目标月租高S${gap:g}；这是可权衡的价格差，不是已获同意增加预算。'
            if chinese else f'S${gap:g} above your approximate S${target.value:g} monthly target; '
            'this is a tradeoff to consider, not an accepted budget increase. ')
        missed = tuple(field for field in missed if field != F.BUDGET_TARGET_MONTHLY_SGD)
    if not missed:
        return prefix
    labels = [FIELD_LABELS.get(FIELD_MAP.get(field, field.value), field.value) for field in missed]
    if chinese:
        return prefix + "这套仍有取舍：未满足你的软偏好（" + "、".join(labels) + "）。原偏好和硬性条件保持不变；并非完全匹配。"
    return prefix + "Tradeoff: these soft preferences are unmet (" + ", ".join(f.value for f in missed) + "). Your original preferences and hard limits remain unchanged; this is not a complete match. "

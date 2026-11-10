"""Disclose only evidenced soft misses from the canonical assessment."""
from api.domain.candidate_evaluation import FIELD_MAP
from api.domain.listing_claims import FIELD_LABELS


def compromise_text(decision, *, chinese=True):
    if decision.candidate_evaluation is None:
        return ""
    criteria = decision.candidate_evaluation.criteria
    missed = tuple(dict.fromkeys(c.criterion for c in criteria
        if c.severity == "soft" and c.result == "fail"
        and c.freshness == "current" and c.evidence_ref))
    if not missed:
        return ""
    labels = [FIELD_LABELS.get(FIELD_MAP.get(field, field.value), field.value) for field in missed]
    if chinese:
        return "这套作为取舍备选：未满足你的软偏好（" + "、".join(labels) + "）。原偏好和硬性条件保持不变；并非完全匹配。"
    return "Tradeoff alternative: these soft preferences are unmet (" + ", ".join(f.value for f in missed) + "). Your original preferences and hard limits remain unchanged; this is not a complete match. "

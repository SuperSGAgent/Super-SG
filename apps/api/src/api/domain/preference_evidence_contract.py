"""Reject source/proposal contradictions; never extract or rewrite a need."""
import re

from api.domain.preferences import PreferenceField as F
from api.domain.preferences import (
    PreferencePatchError,
    PreferenceStrength,
    explicit_strength,
)
from api.domain.rental_language import commute_minutes
from api.domain.requirement_semantics import requirement_clauses


def window_requirement(value):
    return bool(re.fullmatch(
        r"(?:最好|希望|优先|尽量|需要|必须|想要)?(?:有窗(?:户)?|带窗|窗户)(?:最好|优先|更好|比较好|加分)?|"
        r"(?:prefer(?:ably)?\s+)?(?:with\s+)?(?:a\s+)?windows?", str(value).strip(), re.IGNORECASE))


def validate_requirement_evidence(op, index):
    if op.op != 'set':
        return
    clauses = requirement_clauses(op.evidence_text)
    relevant = []
    if op.field == F.COMMUTE_MAX_MINUTES:
        relevant = [c for c in clauses if commute_minutes(c) == op.value]
    elif op.field == F.AMENITIES and window_requirement(op.value):
        relevant = [c for c in clauses if re.search(r"有窗|带窗|\bwindows?\b", c, re.IGNORECASE)]
        if not relevant or any(re.search(
                r"(?:不要求|不需要|不用强求|无所谓)\s*(?:一定|必须)?\s*(?:有窗|带窗|窗户)|"
                r"(?:有窗|带窗|窗户).{0,4}无所谓|无窗也可以|"
                r"(?:no need(?: for)?|don't need|do not need)\s+(?:a\s+)?windows?|"
                r"windows?\s+(?:is\s+|are\s+)?not required|indifferent.{0,12}windows?|no windows?",
                c, re.IGNORECASE) for c in relevant):
            raise PreferencePatchError('window preference is not positively authorized',
                path=f'patch.operations.{index}.value', reason='amenity_evidence_mismatch', field=op.field)
    for clause in relevant:
        strength, conflict = explicit_strength(clause, approximate=op.field == F.COMMUTE_MAX_MINUTES)
        if (op.field == F.COMMUTE_MAX_MINUTES and strength is None and not conflict
                and re.search(r"(?:分钟|minutes?|mins?)\s*(?:以内|之内|内)|不超过|最多|上限|\bwithin\b|\bat most\b|\bno more than\b", clause, re.IGNORECASE)):
            strength = PreferenceStrength.HARD
        if conflict or (strength is not None and op.strength != strength):
            raise PreferencePatchError('explicit requirement strength disagrees',
                path=f'patch.operations.{index}.strength', reason='explicit_strength_mismatch', field=op.field,
                expected_strength=strength if not conflict else None, actual_strength=op.strength)

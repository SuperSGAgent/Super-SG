"""Effective minimum capability of an accepted cooking report, not ad policy."""
import re
from enum import StrEnum


class CookingMinimum(StrEnum):
    LIGHT = "light"
    NORMAL = "normal"


def quoted_cooking_minimum(quote):
    """Only unambiguous affirmative clauses; cancellation never adds a need."""
    levels = set()
    for clause in re.split(r"[，,。；;\n]", quote or ""):
        if re.search(r"假设|如果|例如|比如|是否|要不要|[?？]|\b(?:if|suppose|whether)\b", clause, re.IGNORECASE):
            continue
        if re.search(r"取消|不再要求|不要求|不需要|不用|不必|no longer|not required", clause, re.IGNORECASE):
            continue
        if re.search(r"不能|不可|不接受|\b(?:no|don't|do not)\b", clause, re.IGNORECASE):
            continue
        if re.search(r"正常(?:做)?(?:晚饭|做饭)|(?<!不)炒菜|不是只煮面|非仅小煮|not just light cooking", clause, re.IGNORECASE):
            levels.add(CookingMinimum.NORMAL)
        elif re.search(r"(?:只(?:要|需|需要)?|能|可以|允许|接受).{0,6}(?:小煮|简单煮)|(?:小煮|简单煮).{0,6}(?:即可|就行|足够)|\blight cooking\b", clause, re.IGNORECASE):
            levels.add(CookingMinimum.LIGHT)
    return next(iter(levels)) if len(levels) == 1 else None


def effective_cooking_minimum(state):
    values = {v.field.value: v for v in state.values}
    canonical = values.get("cooking.required")
    if canonical is not None:
        return quoted_cooking_minimum(canonical.evidence_text) if canonical.value is True else None
    legacy = values.get("policy.cooking")
    return quoted_cooking_minimum(legacy.evidence_text) if legacy else None


def cooking_evidence_changes(op, previous):
    return (op.field.value in {"cooking.required", "policy.cooking"}
        and quoted_cooking_minimum(op.evidence_text) is not None
        and quoted_cooking_minimum(op.evidence_text) != quoted_cooking_minimum(previous.evidence_text))


def validate_cooking_transition(original, current, message):
    requested = quoted_cooking_minimum(message)
    previous = effective_cooking_minimum(original)
    if (requested is not None and previous is not None and requested != previous
            and effective_cooking_minimum(current) != requested):
        raise ValueError("COOKING_MINIMUM_CHANGE_NOT_SAVED: submit the current cooking_minimum and its literal quote before claiming or executing the downgrade")

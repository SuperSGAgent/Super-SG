"""Read-side materiality: source uncertainty is not automatically a user question."""
import re
from typing import Literal

from pydantic import BaseModel

from api.domain.preferences import PreferenceField as F
from api.domain.requirement_semantics import (
    household_pet_literal,
    normalized_frequency,
    workplace_literal,
)


class ClarificationAssessment(BaseModel):
    kind: Literal["user_decision", "already_stated", "internal_normalization", "not_yet_material"]
    ask_user: bool


def assess_clarification(item, state):
    known = {v.field for v in state.values}
    if item.field == F.DESTINATION_SCHOOL and known & {F.LOCATION_AREA, F.DESTINATION_WORKPLACE, F.DESTINATION_FREQUENT} and not re.search(r"必须|只能|must|only|\d+\s*(?:分钟|minutes)", item.evidence_text, re.IGNORECASE):
        return ClarificationAssessment(kind="not_yet_material", ask_user=False)
    if item.field == F.LOCATION_AREA and known & {F.DESTINATION_WORKPLACE, F.DESTINATION_SCHOOL, F.DESTINATION_FREQUENT} and re.search(r"(?:不用|不必|不需要|不一定|无须|do not need|don't need).{0,20}(?:公司|办公室|工作|office|workplace|there)", item.evidence_text, re.IGNORECASE):
        return ClarificationAssessment(kind="already_stated", ask_user=False)
    # A real unresolved choice always remains a question; older values do not
    # justify ignoring a new conflicting request.
    if re.search(r"还没决定|不确定|没想好|not sure|undecided|haven't decided", item.evidence_text, re.IGNORECASE):
        return ClarificationAssessment(kind="user_decision", ask_user=True)
    if item.field == F.POLICY_PETS and (
        household_pet_literal(item.evidence_text) not in (None, "none")
        or any(v.field == F.HOUSEHOLD_PETS and v.value != "none" for v in state.values)
    ):
        return ClarificationAssessment(kind="already_stated", ask_user=False)
    if item.field == F.DESTINATION_WORKPLACE and workplace_literal(item.evidence_text):
        return ClarificationAssessment(kind="already_stated", ask_user=False)
    if item.field == F.COMMUTE_FREQUENCY and normalized_frequency(item.evidence_text):
        return ClarificationAssessment(kind="already_stated", ask_user=False)
    if re.search(r"结构|格式|校验|schema|parser|validation|format", item.reason, re.IGNORECASE):
        return ClarificationAssessment(kind="internal_normalization", ask_user=False)
    return ClarificationAssessment(kind="user_decision", ask_user=True)


def actionable_search_scope(state):
    known = {v.field for v in state.values}
    return F.RENTAL_MODE in known and bool(known & {F.BUDGET_MAX_MONTHLY_SGD, F.BUDGET_TARGET_MONTHLY_SGD}) and bool(known & {
        F.LOCATION_AREA, F.DESTINATION_WORKPLACE, F.DESTINATION_SCHOOL, F.DESTINATION_FREQUENT,
    })

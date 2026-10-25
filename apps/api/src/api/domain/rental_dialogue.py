"""Read-only rental readiness hints, not a generic intent/keyword router."""
from pydantic import BaseModel, ConfigDict

from api.domain.preferences import PreferenceField as F

_PRICE_FIELDS = {F.BUDGET_MAX_MONTHLY_SGD, F.BUDGET_TARGET_MONTHLY_SGD, F.TWO_OCCUPANT_BUDGET}
_INTRO_FIELDS = {F.RENTAL_MODE, F.DESTINATION_SCHOOL, F.DESTINATION_WORKPLACE, F.DESTINATION_FREQUENT}


class RentalDialoguePolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    initial_scope_only: bool
    budget_known: bool
    budget_answered_flexible_or_declined: bool
    automatic_comparison_ready: bool


def rental_dialogue_policy(state):
    fields = {v.field for v in state.values}
    budget_answered = any(a.field in _PRICE_FIELDS and a.status in {"flexible", "declined"}
        for a in state.consultation.acknowledgements)
    return RentalDialoguePolicy(
        initial_scope_only=bool(fields) and fields <= _INTRO_FIELDS and not budget_answered,
        budget_known=bool(fields & _PRICE_FIELDS),
        budget_answered_flexible_or_declined=budget_answered,
        automatic_comparison_ready=bool(fields & (_PRICE_FIELDS | {F.COMMUTE_MAX_MINUTES})) or budget_answered)

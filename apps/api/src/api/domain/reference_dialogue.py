"""Rental endpoint sufficiency; no state edits, intent router or prose rewriting."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from api.domain.campus_references import campus_query
from api.domain.location_catalog import station_reference
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceField


class ReferenceDialoguePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    status: Literal["usable_reference", "lookup_needed"]
    labels: tuple[str, ...]
    exact_address_question_required: bool = False
    instruction: str


def reference_dialogue_policy(state, observations):
    labels = []
    for value in state.values:
        if value.field not in {PreferenceField.DESTINATION_SCHOOL,
                PreferenceField.DESTINATION_WORKPLACE, PreferenceField.DESTINATION_FREQUENT}:
            continue
        name = str(value.value)
        ref = station_reference(name)
        if ref or campus_query(name):
            labels.append(name)
    identity = state_identity(state)
    for value in observations.values():
        if (value.get("preference_identity") == identity
                and (value.get("measured_reference_route") or value.get("verified_route"))):
            label = value.get("destination_reference", {}).get("label")
            if label:
                labels.append(label)
    return ReferenceDialoguePolicy(status="usable_reference" if labels else "lookup_needed",
        labels=tuple(dict.fromkeys(labels)), instruction=(
            "These default/resolved endpoints suffice for useful reference advice. Do not ask the user for a company building, campus, exit or exact address to improve precision. State omitted access once; precision can be offered only if the user asks. Specific user endpoints always take precedence."
            if labels else "Try the admitted lookup when useful. Only a material unresolved ambiguity after lookup warrants one natural clarification; no route form or automatic building question."))

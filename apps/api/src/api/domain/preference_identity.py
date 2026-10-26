"""Semantic lookup identity; never replaces the linear conversation revision fence."""

import hashlib
import json


def state_identity(state):
    from api.domain.cooking_need import effective_cooking_minimum
    return hashlib.sha256(
        json.dumps(
            {
                "profile": state.profile.value,
                "values": [
                    (v.field.value, v.value, v.strength.value, v.importance.value)
                    for v in sorted(state.values, key=lambda v: v.field.value)
                ],
                "pending": [
                    v.model_dump(mode="json") for v in state.pending_clarifications
                ],
                "feedback": state.consultation.listing_feedback.model_dump(mode="json"),
                **({"cooking_minimum": effective_cooking_minimum(state)}
                   if effective_cooking_minimum(state) is not None else {}),
            },
            sort_keys=True,
            default=str,
        ).encode()
    ).hexdigest()

"""Semantic lookup identity; never replaces the linear conversation revision fence."""

import hashlib
import json


def state_identity(state):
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
            },
            sort_keys=True,
            default=str,
        ).encode()
    ).hexdigest()

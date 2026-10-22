"""Owned workflow checkpoints; never a semantic-quality success assertion.

Only typed preference data already bound to the current task is retained. Raw
provider content, runtime configuration and model context are never copied.
"""

from api.domain.preferences import PreferencePatch, PreferenceState


def patch_checkpoint(patch: PreferencePatch | None) -> dict:
    if patch is None:
        return {"version": "preference-trace-v1", "available": False}
    return {
        "version": "preference-trace-v1",
        "available": True,
        "base_revision": patch.base_revision,
        "operations": [
            {
                key: value
                for key, value in op.model_dump(mode="json").items()
                if key in {"op", "field", "value", "strength", "importance", "evidence_text"}
            }
            for op in patch.operations
        ],
        "clarifications": [item.field.value for item in patch.clarifications],
        "acknowledgements": [
            {"field": item.field.value, "status": item.status}
            for item in patch.acknowledgements
        ],
    }


def state_checkpoint(state: PreferenceState) -> dict:
    return {
        "version": "preference-trace-v1",
        "revision": state.revision,
        "values": [
            {"field": v.field.value, "value": v.value, "strength": v.strength.value,
             "importance": v.importance.value, "evidence_text": v.evidence_text}
            for v in state.values
        ],
        "pending_fields": [p.field.value for p in state.pending_clarifications],
    }

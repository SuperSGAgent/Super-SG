from api.domain.preferences import PreferenceOperation, PreferencePatch, PreferenceState
from api.services.preference_trace import patch_checkpoint, state_checkpoint


def test_unavailable_model_proposal_is_not_fabricated_from_fallback():
    assert patch_checkpoint(None) == {"version": "preference-trace-v1", "available": False}


def test_original_proposal_and_recovered_checkpoint_cannot_mutate_each_other():
    patch = PreferencePatch(base_revision=0, operations=(PreferenceOperation(
        op="set", field="location.area", value="north", strength="hard",
        source_message_id="current", evidence_text="north",
    ),))
    before = patch_checkpoint(patch)
    recovered = patch.model_copy(update={"operations": ()})
    assert patch_checkpoint(recovered)["operations"] == []
    assert before["operations"][0]["value"] == "north"
    assert "source_message_id" not in before["operations"][0]


def test_state_trace_does_not_copy_internal_rejection_ids_or_configuration():
    state = PreferenceState()
    state.consultation.listing_feedback.rejected_listing_ids = ("00000000-0000-0000-0000-000000000001",)
    checkpoint = state_checkpoint(state)
    assert set(checkpoint) == {"version", "revision", "values", "pending_fields"}
    assert "listing_feedback" not in str(checkpoint)
    assert "00000000" not in str(checkpoint)

from test_rental_advisor_dialogues import inventory, parse

from api.services.rental_advisor import choose_decision
from api.services.rental_extraction import explicit_preview_control, extraction_reply


def test_exact_offered_preview_command_changes_no_preferences_or_model_claim():
    control = explicit_preview_control("先看初步候选", 7)
    assert control and control.patch.base_revision == 7
    assert (
        not control.patch.operations
        and not control.patch.clarifications
        and not control.patch.acknowledgements
    )
    assert explicit_preview_control("预算改成5000，先看初步候选", 7) is None
    assert extraction_reply("保留原条件", "control", "先看初步候选") == "保留原条件"


def test_explicit_preview_control_is_not_blocked_as_unparsed_new_requirement():
    state = parse("NUS")
    before = state.model_dump_json()
    decision = choose_decision(
        state,
        "先看初步候选",
        inventory("pending", "pending"),
        extraction_status="control",
    )
    assert (
        decision.action == "preview"
        and len(decision.candidate_ids) == 2
        and decision.blockers
    )
    assert (
        state.model_dump_json() == before
        and decision.policy_version == "advisor-policy-v11"
    )


def test_fenced_async_completion_preserves_preview_but_new_user_turn_does_not_inherit_it():
    state = parse("NUS")
    state.consultation.last_action = "preview"
    result = inventory("pending", "pending")
    assert choose_decision(state, "", result, continue_preview=True).action == "preview"
    assert choose_decision(state, "换个预算", result).action != "preview"

from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.reference_dialogue import reference_dialogue_policy


def state(place):
    return PreferenceState(values=(PreferenceValue(field="destination.workplace",
        value=place, strength="hard", source_message_id="user", evidence_text=place),))


def test_default_mrt_reference_suffices_without_company_building_question():
    policy = reference_dialogue_policy(state("Tampines"), {})
    assert policy.status == "usable_reference" and policy.labels == ("Tampines",)
    assert not policy.exact_address_question_required


def test_lookup_failure_does_not_turn_into_a_mandatory_form():
    policy = reference_dialogue_policy(state("An unknown office"), {})
    assert policy.status == "lookup_needed" and not policy.labels
    assert not policy.exact_address_question_required


def test_only_current_owned_route_reference_can_supply_extra_endpoint_label():
    current = state("My office building")
    observation = {"measured_reference_route": True, "preference_identity": state_identity(current),
        "destination_reference": {"label": "My office building"}}
    assert reference_dialogue_policy(current, {"source": observation}).status == "usable_reference"
    observation["preference_identity"] = "old task or stale state"
    assert reference_dialogue_policy(current, {"source": observation}).labels == ()

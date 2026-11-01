"""Shared required-input semantics do not invent destination or permission."""
import pytest

from api.domain.preferences import PreferenceField as F
from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.rental_readiness import (
    DESTINATION_FIELDS,
    intake_reply,
    rental_input_assessment,
    rental_readiness,
    requirement_answer_fields,
)


def state(*destinations, core=True):
    fields = [(F.BUDGET_MAX_MONTHLY_SGD, 1580), (F.HOUSEHOLD_OCCUPANTS, 1)] if core else []
    fields += list(destinations)
    return PreferenceState(values=tuple(PreferenceValue(field=field, value=value, strength='hard',
        source_message_id='owned-input', evidence_text=str(value)) for field, value in fields))


def test_personal_missing_destination_is_one_alternative_requirement_not_three_questions():
    policy = rental_input_assessment(state(), personal_comparison=True)
    assert not policy.ready and len(policy.requirements) == 1
    assert policy.next_requirement.kind == 'destination'
    assert policy.next_requirement.target_fields == DESTINATION_FIELDS
    assert policy.next_requirement.answer_mode == 'any_of'
    assert '学校' in intake_reply(policy) and 'workplace' in intake_reply(policy, chinese=False)
    assert rental_readiness(state()).ready
    assert rental_input_assessment(state()).ready  # source/default remains unchanged


def test_singleton_order_and_exact_existing_core_wording_stay_unchanged():
    policy = rental_input_assessment(state(core=False), personal_comparison=True)
    assert [r.kind for r in policy.requirements] == ['budget', 'party', 'destination']
    assert all(r.answer_mode == 'singleton' and len(r.target_fields) == 1 for r in policy.requirements[:2])
    assert intake_reply(policy) == intake_reply(rental_readiness(state(core=False)))


@pytest.mark.parametrize('destinations', [
    ((F.DESTINATION_SCHOOL, 'provider-unresolved-place'),),
    ((F.DESTINATION_SCHOOL, 'NUS'), (F.DESTINATION_WORKPLACE, 'SMU')),
])
def test_supplied_unresolved_or_multiple_destinations_are_not_missing_user_input(destinations):
    accepted = state(*destinations)
    assert rental_input_assessment(accepted, personal_comparison=True).ready
    assert [(v.field, v.value) for v in accepted.values if v.field in DESTINATION_FIELDS] == list(destinations)


@pytest.mark.parametrize('field', DESTINATION_FIELDS)
def test_destination_answer_requires_same_current_accepted_set_alias(field):
    requirement = rental_input_assessment(state(), personal_comparison=True).next_requirement
    assert requirement_answer_fields(requirement, accepted={field.value}, current_values={field.value}) == (field.value,)
    assert requirement_answer_fields(requirement, accepted={field.value}, current_values=set(),
        current_acknowledgements={field.value}) == ()
    assert requirement_answer_fields(requirement, accepted=set(), current_values={field.value}) == ()
    assert requirement_answer_fields(requirement, accepted={'location.area'}, current_values={'location.area'}) == ()

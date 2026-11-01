"""User acceptance/planning is not a fabricated hard property constraint."""
import pytest

from api.domain.preferences import PreferenceField as F
from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.rental_need_changes import RentalNeedChanges
from api.services.rental_search import search_request_for_preferences


@pytest.mark.parametrize('quote', ['可以签一年', '租一年', '一年也可以', 'I can rent for one year'])
def test_acceptable_or_planned_new_lease_is_not_hard_unknown_screening(quote):
    term = 'one year' if 'year' in quote else '一年'
    action = RentalNeedChanges(lease_term=term).to_action(quote)
    assert len(action.operations)==1 and action.operations[0].s=='soft'
    assert action.operations[0].q==quote
    state=PreferenceState(values=(PreferenceValue(field=F.LEASE_TERM,value=term,
        strength='soft',source_message_id='owned-current',evidence_text=quote),))
    assert all(c.kind=='SOFT' for c in search_request_for_preferences(state).criteria)


@pytest.mark.parametrize('quote',['必须租一年','至少租一年','只接受签一年','I must rent for one year'])
def test_explicit_strict_lease_stays_hard_even_if_model_omits_strength(quote):
    term='one year' if 'year' in quote else '一年'
    action=RentalNeedChanges(lease_term=term).to_action(quote)
    assert action.operations[0].s=='hard'


def test_hard_budget_elsewhere_cannot_harden_acceptable_lease():
    action=RentalNeedChanges(lease_term='一年',budget_ceiling_sgd=1500).to_action('预算必须不超1500，可以签一年')
    assert {o.f.value:o.s for o in action.operations}=={'lease.term':'soft','budget.max_monthly_sgd':'hard'}


def test_existing_hard_lease_is_not_silently_relaxed_by_restating_value():
    prior=PreferenceState(values=(PreferenceValue(field=F.LEASE_TERM,value='一年',strength='hard',
        source_message_id='previous-owned',evidence_text='必须租一年'),))
    assert RentalNeedChanges(lease_term='一年').to_action('租一年',prior_state=prior).operations[0].s=='hard'
    assert RentalNeedChanges(lease_term='一年').to_action('现在一年也可以，租期灵活',prior_state=prior).operations[0].s=='soft'


def test_strength_only_has_no_authority_to_remove_a_requirement():
    with pytest.raises(ValueError,match='LEASE_STRENGTH_REQUIRES_A_VALUE'):
        RentalNeedChanges(lease_is_mandatory=False).to_action('只讨论，不改条件')

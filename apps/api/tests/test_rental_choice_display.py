"""Display existing canonical choice values without internal tool vocabulary."""
import pytest

from api.domain.preferences import PreferenceState, PreferenceValue
from api.services.rental_preferences import project_constraints


@pytest.mark.parametrize('field,value,display', [
    ('policy.visitors','required','需要允许访客'),
    ('policy.visitors','not_required','不带访客'),
    ('policy.visitors','flexible','不作要求'),
    ('household.pets','none','不带宠物'),
    ('household.pets','一只猫','一只猫'),
])
def test_display_does_not_mutate_canonical_acceptance(field,value,display):
    state=PreferenceState(values=(PreferenceValue(field=field,value=value,strength='hard',
        source_message_id='owned',evidence_text='当前用户原话'),))
    assert project_constraints(state)[0]['value']==display
    assert state.values[0].value==value

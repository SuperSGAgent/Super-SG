"""Scoped typed room relations, not whole-sentence template recognition."""
import pytest

from api.domain.preferences import (
    PreferencePatch,
    PreferenceState,
    apply_preference_patch,
)
from api.domain.renter_actor import bind_renter_actor_context


@pytest.mark.parametrize('message,field,value',[
    ('独卫不是我的条件','private_bathroom.required',False),
    ('我并不把独卫列为要求','private_bathroom.required',False),
    ('我要求网络和水电包含在租金里','utilities_included.required',True),
    ('水电和网络必须包含在房租里','utilities_included.required',True),
    ('屋主住不住都行','landlord_resident.accepted',True),
    ('浴室必须只给我用','private_bathroom.required',True),
    ('我先接受跟屋主同住','landlord_resident.accepted',True),
    ('我现在的选择是绝不与屋主同住','landlord_resident.accepted',False),
    ('我并不要求水电包含在租金里','utilities_included.required',False),
])
def test_original_current_operand_relation_and_signed_operator(message,field,value):
    saved=write(message,field,value).values[0]
    assert saved.value is value and saved.evidence_text==message


def write(message,field,value,quote=None,reports=()):
    identity={'owner_id':'owner','task_id':'task','epoch':0,'message_id':'current'}
    actor=bind_renter_actor_context(reports=(*reports,message),current_message=message,owned_context=identity)
    patch=PreferencePatch(base_revision=0,operations=[{'op':'set','field':field,'value':value,
        'strength':'hard','source_message_id':'current','evidence_text':quote or message}])
    return apply_preference_patch(PreferenceState(),patch,client_message_id='current',user_message=message,
        proposed_profile=None,strict_proposal=True,actor_context=actor,owned_context=identity).state


@pytest.mark.parametrize('message,field,value',[
    ('我要求水电不要包含在租金里','utilities_included.required',True),
    ('不是我必须包水电','utilities_included.required',False),
    ('不是我必须包水电','utilities_included.required',True),
    ('不把屋主同住列为要求','landlord_resident.accepted',False),
    ('不把屋主同住列为要求','landlord_resident.accepted',True),
    ('浴室必须只给她用','private_bathroom.required',True),
    ('广告说水电必须包含在租金里','utilities_included.required',True),
    ('如果独卫不是我的条件呢？','private_bathroom.required',False),
    ('网络和水电怎么算还不知道','utilities_included.required',False),
])
def test_unknown_or_wrong_argument_or_scope_cannot_supply_relation(message,field,value):
    with pytest.raises(ValueError):write(message,field,value)


def test_later_independent_quoted_speaker_cannot_own_earlier_renter_or_later_renter():
    message='我可以与屋主同住，他说“别要求独卫”；但我要求独卫。'
    assert write(message,'landlord_resident.accepted',True,quote='我可以与屋主同住').values[0].value is True
    assert write(message,'private_bathroom.required',True,quote='但我要求独卫').values[0].value is True
    with pytest.raises(ValueError):write(message,'private_bathroom.required',False,quote='别要求独卫')


def test_postposed_speech_attribution_is_not_independent_quoted_speaker():
    with pytest.raises(ValueError):write('我能跟屋主住，屋主说的','landlord_resident.accepted',True,quote='我能跟屋主住')


def test_explicit_current_resident_replaces_prior_proxy_without_adopting_history():
    prior='我替叔叔找房，我不入住，实际是叔叔一个人住。'
    message='之前我替叔叔找，现在是我自己入住。我可以跟屋主住。'
    assert write(message,'landlord_resident.accepted',True,quote='我可以跟屋主住',reports=(prior,)).values[0].value is True
    with pytest.raises(ValueError):write('如果之前我替叔叔找，现在是我自己入住。我可以跟屋主住。',
        'landlord_resident.accepted',True,quote='我可以跟屋主住',reports=(prior,))


@pytest.mark.parametrize('value',[True,False])
def test_explicit_exclusive_resident_is_not_the_helper(value):
    message='这是我替叔叔问的，叔叔才住。我本人能跟屋主住，但叔叔还没决定。'
    with pytest.raises(ValueError):write(message,'landlord_resident.accepted',value,quote='我本人能跟屋主住')

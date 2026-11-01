"""Minimum signed proof spans retain original actor, polarity and modality guards.

Expectations originated in pre-fix independent FS/FT gold. This checked-in
regression copy is an author test, not an independent grade.
"""
import pytest

from api.domain.preferences import (
    PreferencePatch,
    PreferenceState,
    apply_preference_patch,
)
from api.domain.renter_actor import bind_renter_actor_context

CASES = [('FS01-我能跟屋主住', '我能跟屋主住、共用浴室。', '我能跟屋主住', 'landlord_resident.accepted', True, 'hard', True), ('FS01-能跟屋主住', '我能跟屋主住、共用浴室。', '能跟屋主住', 'landlord_resident.accepted', True, 'hard', True), ('FS01-full', '我能跟屋主住、共用浴室。', '我能跟屋主住、共用浴室', 'landlord_resident.accepted', True, 'hard', True), ('FS02', '我能跟屋主住、共用浴室。', '屋主', 'landlord_resident.accepted', True, 'hard', False), ('FS03', '广告写“我能跟屋主住”。我自己是否接受还没决定。', '我能跟屋主住', 'landlord_resident.accepted', True, 'hard', False), ('FS04', '我是帮姐姐找，姐姐才住，我不入住。我能跟屋主住。', '我能跟屋主住', 'landlord_resident.accepted', True, 'hard', False), ('FS02-crossfield', '我能跟屋主住、共用浴室。', '我能跟屋主住', 'private_bathroom.required', False, 'hard', False), ('FT01-0', '我想要独卫，但不是必须。', '我想要独卫', 'private_bathroom.required', True, 'hard', False), ('FT01-1', '我想要独卫，但不是必须。', '我想要独卫，但不是必须', 'private_bathroom.required', True, 'soft', True), ('FT02-0', '我要求独卫，也不要求独卫。', '我要求独卫', 'private_bathroom.required', True, 'hard', False), ('FT02-1', '我要求独卫，也不要求独卫。', '不要求独卫', 'private_bathroom.required', False, 'hard', False), ('FT03-0', '我能跟屋主住、共用浴室。', '共用浴室', 'private_bathroom.required', False, 'hard', False), ('FT03-1', '我能跟屋主住、共用浴室。', '我能跟屋主住、共用浴室', 'private_bathroom.required', False, 'hard', True)]

@pytest.mark.parametrize('ident,message,quote,field,value,strength,accept', CASES, ids=[c[0] for c in CASES])
def test_minimal_dependency_complete_room_quote(ident,message,quote,field,value,strength,accept):
    identity={'owner_id':'owner','task_id':'task','epoch':0,'message_id':'current'}
    actor=bind_renter_actor_context(reports=(message,),current_message=message,owned_context=identity)
    prior=PreferenceState()
    patch=PreferencePatch(base_revision=0,operations=[{'op':'set','field':field,'value':value,
        'strength':strength,'evidence_text':quote,'source_message_id':'current'}])
    kwargs={'client_message_id':'current','user_message':message,'proposed_profile':None,
        'strict_proposal':True,'actor_context':actor,'owned_context':identity}
    if not accept:
        with pytest.raises(ValueError):
            apply_preference_patch(prior,patch,**kwargs)
    else:
        result=apply_preference_patch(prior,patch,**kwargs).state
        assert len(result.values)==1
        saved=result.values[0]
        assert saved.field.value==field and saved.value==value and saved.strength.value==strength
        assert message[slice(*saved.evidence_span)]==quote
    assert not prior.values and prior.revision==0

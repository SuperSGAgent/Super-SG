"""The existing strict writer must prove proposed subject, polarity and strength."""
import pytest

from api.domain.preferences import (
    PreferencePatch,
    PreferenceState,
    apply_preference_patch,
)


def write(message, field, value, strength='hard', quote=None):
    return apply_preference_patch(PreferenceState(), PreferencePatch(base_revision=0,
        operations=[{'op': 'set', 'field': field, 'value': value, 'strength': strength,
            'source_message_id': 'current', 'evidence_text': quote or message}]),
        client_message_id='current', user_message=message, proposed_profile=None,
        strict_proposal=True).state


@pytest.mark.parametrize('message', [
    '我们夫妻两人，房租总上限1800，水电另列。不要求独立卫浴。请按这些条件继续找两项。',
    '我们夫妻两人，房租最多1800。现在暂停新搜索和路线，给我联系前的三个问题。',
    '不需要独卫', '房租最多1800，杂费未知',
    '如果需要独卫呢？', '广告说需要独卫', '屋主说必须有独卫',
])
def test_negative_missing_or_noncurrent_bathroom_never_becomes_new_positive(message):
    with pytest.raises(ValueError):
        write(message, 'private_bathroom.required', True)


@pytest.mark.parametrize('message,field,value,strength', [
    ('我必须有独立卫浴', 'private_bathroom.required', True, 'hard'),
    ('独卫加分', 'private_bathroom.required', True, 'soft'),
    ('不要求独立卫浴', 'private_bathroom.required', False, 'hard'),
    ('独卫不是硬性要求', 'private_bathroom.required', False, 'hard'),
    ('必须包水电', 'utilities_included.required', True, 'hard'),
    ('不要求包水电', 'utilities_included.required', False, 'hard'),
    ('包不包水电都可以', 'utilities_included.required', False, 'hard'),
    ('接受屋主同住，不抽烟不养宠物，不煮饭不带访客。', 'landlord_resident.accepted', True, 'hard'),
    ('不接受屋主同住', 'landlord_resident.accepted', False, 'hard'),
    ('不抽烟不养宠物，不煮饭不带访客。', 'cooking.required', False, 'hard'),
])
def test_current_signed_boolean_reports_remain_valid(message, field, value, strength):
    assert write(message, field, value, strength).values[0].value is value


@pytest.mark.parametrize('field,message,value,strength', [
    ('private_bathroom.required', '独卫加分', True, 'hard'),
    ('utilities_included.required', '房租最多1800，水电另列，费用没确认', True, 'hard'),
    ('utilities_included.required', '广告说包水电', True, 'hard'),
    ('landlord_resident.accepted', '屋主说可以同住', True, 'hard'),
    ('cooking.required', '不需要做饭', True, 'hard'),
])
def test_subject_polarity_and_strength_are_not_caller_authority(field, message, value, strength):
    with pytest.raises(ValueError):
        write(message, field, value, strength)


def test_COMP03_explicit_current_report_act_keeps_actual_occurrence_not_quoted_first():
    from api.domain.rental_need_changes import RentalNeedChanges
    from api.domain.rental_user_choices import project_user_choices
    message = '广告说：‘我不养宠物’。我自己现在明确说：我不养宠物。'
    facts = [f for f in project_user_choices((message,)) if f.topic == 'pets']
    assert len(facts) == 1 and facts[0].span == (21, 26)
    current = RentalNeedChanges(pets='不养宠物', evidence_clauses={'pets': 1}).to_action(message)
    assert write(message, 'household.pets', 'none', quote=current.operations[0].q).values[0].value == 'none'
    with pytest.raises(ValueError):
        write(message, 'household.pets', 'none', quote='广告说：‘我不养宠物’')


def test_reported_quotation_cannot_drop_its_origin_at_sentence_boundary():
    from api.domain.rental_user_choices import project_user_choices
    message = '广告说：“介绍。不养宠物。房间有空调。”'
    assert not project_user_choices((message,))
    with pytest.raises(ValueError):
        write(message, 'household.pets', 'none', quote='不养宠物')

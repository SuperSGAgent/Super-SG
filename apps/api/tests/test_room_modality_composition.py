"""Signed value and obligation strength compose at the same owned occurrence."""
import pytest
from test_shared_room_boolean_evidence import write


@pytest.mark.parametrize('message,field,value,strength', [
    ('水电包不包都可以', 'utilities_included.required', False, 'soft'),
    ('含不含水电都行', 'utilities_included.required', False, 'hard'),
    ('水电含不含无所谓', 'utilities_included.required', False, 'hard'),
    ('不想和屋主一起住', 'landlord_resident.accepted', False, 'hard'),
    ('不能与房东一起住', 'landlord_resident.accepted', False, 'hard'),
    ('我接受和屋主一起住', 'landlord_resident.accepted', True, 'hard'),
    ('独立卫生间更好但不是必须', 'private_bathroom.required', True, 'soft'),
    ('独卫加分但不强求', 'private_bathroom.required', True, 'soft'),
])
def test_same_subject_signed_preferences_compose(message, field, value, strength):
    saved = write(message, field, value, strength).values[0]
    assert saved.value is value and saved.evidence_text == message
    assert saved.strength == strength


@pytest.mark.parametrize('message,value,strength', [
    ('独立卫生间更好但不是必须', True, 'hard'),
    ('不要求独立卫浴', True, 'soft'),
    ('房租最多1800，水电另列', True, 'soft'),
    ('广告说独立卫生间更好但不是必须', True, 'soft'),
    ('如果独立卫生间更好但不是必须呢？', True, 'soft'),
    ('独立卫生间更好但不需要独立卫生间', True, 'soft'),
])
def test_composition_cannot_invent_subject_value_strength_or_authority(message, value, strength):
    with pytest.raises(ValueError):
        write(message, 'private_bathroom.required', value, strength)

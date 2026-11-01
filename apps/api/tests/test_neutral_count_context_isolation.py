"""Literal count proof cannot transfer a poster or later household's identity."""
import pytest

from api.domain.preferences import (
    PreferencePatch,
    PreferenceState,
    apply_preference_patch,
)
from api.domain.rental_language import neutral_resident_count
from api.domain.renter_actor import bind_renter_actor_context


@pytest.mark.parametrize('quote,value', [
    ('两个人入住', 2), ('目前三个人一起入住', 3), ('two people will move in', 2),
    ('我两个人入住', None), ('同事两个人入住', None), ('如果两个人入住', None),
    ('两个人可能入住', None), ('两个人不入住', None), ('两个房间入住', None),
    ('两个人入住？', None), ('两个人入住，朋友说', None),
])
def test_neutral_count_dimension_not_actor_or_modality(quote, value):
    assert neutral_resident_count(quote) == value


@pytest.mark.parametrize('prior', ['实际入住的是弟弟。一个人入住。', '实际入住的是弟弟和妹妹。两个人入住。'])
def test_current_poster_one_cannot_borrow_historical_renter_context(prior):
    message = '我自己住一间房。'
    owned = {'owner_id': 'owner', 'task_id': 'task', 'epoch': 0, 'message_id': 'current'}
    context = bind_renter_actor_context(reports=(prior, message), current_message=message, owned_context=owned)
    assert context.actor_label != 'self'
    patch = PreferencePatch(base_revision=0, operations=[{'op': 'set', 'field': 'household.occupants',
        'value': 1, 'strength': 'hard', 'source_message_id': 'current', 'evidence_text': '我自己住一间房'}])
    with pytest.raises(ValueError):
        apply_preference_patch(PreferenceState(), patch, client_message_id='current', user_message=message,
            proposed_profile=None, strict_proposal=True, actor_context=context, owned_context=owned)


@pytest.mark.parametrize('message,quote', [
    ('实际入住的是弟弟和妹妹。朋友两个人入住。', '朋友两个人入住'),
    ('实际入住的是弟弟和妹妹。同事两个人入住。', '同事两个人入住'),
    ('实际入住的是弟弟和妹妹。两个人入住。实际入住的是甲和乙。', '两个人入住'),
    ('实际入住的是弟弟和妹妹。两个人入住。实际入住的是甲和乙。', '实际入住的是弟弟和妹妹'),
    ('实际入住的是弟弟和妹妹。两个人入住。实际入住的是甲和乙。', '实际入住的是弟弟和妹妹。两个人入住'),
])
def test_equal_count_does_not_hide_another_subject_or_later_role(message, quote):
    patch = PreferencePatch(base_revision=0, operations=[{'op': 'set', 'field': 'household.occupants',
        'value': 2, 'strength': 'hard', 'source_message_id': 'current', 'evidence_text': quote}])
    with pytest.raises(ValueError):
        apply_preference_patch(PreferenceState(), patch, client_message_id='current', user_message=message,
            proposed_profile=None, strict_proposal=True)

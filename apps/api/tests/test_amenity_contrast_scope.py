"""Different facility atoms retain local polarity without clipping ownership."""
import pytest
from test_model_preferences import apply

from api.domain.preferences import PreferenceOperation
from api.domain.rental_amenity_requirements import ground_accepted_amenity_value


@pytest.mark.parametrize('message', [
    '不要求独卫但有窗最好',
    'no need for a private bathroom but prefer a window',
    '有窗最好，但是不要求独卫',
    'prefer a window but no need for a private bathroom',
    '独卫必须有，但有窗更好',
    'a private bathroom is required but preferably a window',
])
def test_facility_local_negation_and_modality_preserve_soft_window_and_full_quote(message):
    state = apply(message, [('amenities', '有窗', 'soft', message)])
    saved = state.values[0]
    assert saved.strength == 'soft'
    assert saved.evidence_text == message
    assert message[slice(*saved.evidence_span)] == message
    op = PreferenceOperation(op='set', field='amenities', value='有窗', strength='soft',
        source_message_id='current', evidence_text=message)
    proof, = ground_accepted_amenity_value(op, 0, message)
    assert message[slice(*proof.source_span)] == proof.source_quote


@pytest.mark.parametrize('message,strength', [
    ('不要求独卫但必须有窗', 'soft'),
    ('no need for a private bathroom but a window is required', 'soft'),
    ('不要求独卫但有窗最好', 'hard'),
    ('有窗但不要求有窗', 'hard'),
    ('独卫必须有但不要求有窗', 'hard'),
    ('朋友说不要求独卫但有窗最好', 'soft'),
    ('广告说不要求独卫但有窗最好', 'soft'),
    ('假如不要求独卫但有窗最好', 'soft'),
    ('The ad says no need for a private bathroom but prefer a window', 'soft'),
])
def test_contrast_does_not_adopt_sources_hypotheses_or_reverse_strength(message, strength):
    with pytest.raises(ValueError):
        apply(message, [('amenities', '有窗', strength, message)])


@pytest.mark.parametrize('word', ['required', 'mandatory', 'essential', 'necessary'])
def test_positive_obligation_words_remain_hard_but_negated_obligations_do_not(word):
    from api.domain.requirement_semantics import assertion_modality
    assert assertion_modality(f'a window is {word}').hard_spans
    relaxed = assertion_modality(f'a window is not {word}')
    assert not relaxed.hard_spans and relaxed.negated_obligation_spans


@pytest.mark.parametrize('message', [
    'The ad says no need for a private bathroom but prefer a window',
    'The ad requires a window',
    '广告说不要求独卫但有窗最好',
    '朋友说不要求独卫但有窗最好',
    '假设不要求独卫但有窗最好',
    '“不要求独卫但有窗最好”',
])
def test_original_owned_scope_cannot_be_clipped_to_affirmative_contrast_tail(message):
    from api.domain.preferences import PreferenceOperation
    quote = 'a window' if 'window' in message else '有窗'
    operation = PreferenceOperation(op='set', field='amenities', value='有窗', strength='soft',
        source_message_id='current', evidence_text=quote)
    with pytest.raises(ValueError):
        ground_accepted_amenity_value(operation, 0, message)


def test_actual_adopted_brother_requirement_keeps_original_actor_scope():
    message = '实际入住的是弟弟，他必须有冷气和游泳池'
    state = apply(message, [('amenities', '必须有冷气和游泳池', 'hard', '他必须有冷气和游泳池')])
    assert state.values[0].strength == 'hard'

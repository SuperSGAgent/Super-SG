"""An advertisement's price-party size is not the current renter's identity."""
import pytest
from test_adjacent_source_question_delivery import O1, accepted

from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceField, PreferenceValue
from api.services.rental_source_consultation import (
    source_consultation_quote,
    source_question_delivery_complete,
)
from api.services.rental_source_question_delivery import source_question_text


@pytest.mark.parametrize('count,helper', [(1, False), (2, False), (None, False), (1, True)])
def test_price_tier_never_references_current_renter_as_two_people(count, helper):
    message = ('我帮朋友核对广告，不是我入住。' if helper else '') + O1
    tools, row = accepted(message, '只看你刚才列出的第一条广告')
    values = tuple(v for v in tools.state.values if v.field != PreferenceField.HOUSEHOLD_OCCUPANTS)
    if count is not None:
        values += (PreferenceValue(field=PreferenceField.HOUSEHOLD_OCCUPANTS,
            value=count, strength='hard', source_message_id='earlier-actual-renter',
            evidence_text=f'实际{count}个人入住'),)
    tools.state = tools.state.model_copy(update={'values': values})
    tools.search_identity = state_identity(tools.state)
    before = tools.state.model_dump(mode='json'), tools.task_state.model_dump(mode='json')
    answer = source_consultation_quote(tools)
    assert '你们两人' not in answer.reply
    assert '具体两人入住资格' not in answer.reply
    assert '广告列有同一房型的双人报价' in answer.reply
    assert '人数上限' in answer.reply and '仍需向屋主确认' in answer.reply
    assert '不能把报价中的人数当作上限' in answer.reply
    assert answer.listing_ids == (row.listing_id,)
    assert source_question_delivery_complete(answer, tools)
    assert before == (tools.state.model_dump(mode='json'), tools.task_state.model_dump(mode='json'))


def test_english_render_retains_two_person_price_without_inventing_the_users_party():
    _, row = accepted(O1, '只看你刚才列出的第一条广告')
    text, quotes = source_question_text(row, 'owned', ('occupancy', 'price_basis'),
        chinese=False, reply_start=11)
    assert 'your two-person' not in text
    assert 'two-person tier is the room total' in text
    assert 'occupancy limit' in text
    for quote in quotes:
        assert getattr(row, quote.field)[quote.source_start:quote.source_end] == quote.text
        assert text[quote.reply_start-11:quote.reply_end-11] == quote.text

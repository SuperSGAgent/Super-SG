"""Actual qualifier proposal and source-card hierarchy regressions, offline."""
import pytest
from test_rental_price_validation import check, fixture

from api.domain.conversation_agent import ConversationContext
from api.domain.cooking_need import effective_cooking_minimum, quoted_cooking_minimum
from api.domain.preferences import PreferenceState
from api.domain.rental_need_changes import ConversationWireStep
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize('amenities,context', [('房间安静、有书桌', [0, 2]), ('有书桌', [0, 1, 2])])
def test_recorded_literal_proposals_stage_party_and_light_cooking_atomically(amenities, context):
    message = '一位女生独住，可小煮就够，希望房间安静、有书桌；请比较预算内、上课方便的选择。'
    proposal = {'action': 'tools', 'calls': [
        {'tool': 'preferences.propose', 'occupants': 1, 'cooking_required': True,
         'cooking_minimum': 'light', 'amenities_preference': amenities,
         'soft_fields': ['amenities_preference'], 'context_clause_indices': context,
         'evidence_clauses': {'occupants': 0, 'cooking_minimum': 1,
                              'cooking_required': 1, 'amenities_preference': 2}},
        {'tool': 'places.lookup', 'query': '国大计算机学院',
         'search_queries': ['National University of Singapore School of Computing']},
        {'tool': 'listings.search'}]}
    state = PreferenceState()
    step = ConversationWireStep.model_validate(proposal).canonical(message, prior_state=state)
    tools = ConversationTools(ConversationContext(preferences=state), message=message, message_id='literal')
    tools.execute(step.calls[0])
    assert effective_cooking_minimum(tools.state) == 'light'
    assert next(v for v in tools.state.values if v.field.value == 'household.occupants').value == 1
    assert not state.values


@pytest.mark.parametrize('quote,expected', [
    ('可小煮就够', 'light'), ('可简单煮就够', 'light'), ('小煮够用', 'light'),
    ('可以小煮即可', 'light'), ('不可小煮就够', None), ('不能小煮', None),
    ('不需要小煮就够', None), ('取消可小煮要求', None), ('如果可小煮就够', None),
    ('假设可小煮就够', None), ('是否可小煮就够？', None),
    ('可小煮吗', None), ('可小煮就够吗', None),
    ('可小煮就够，但我必须炒菜', None), ('必须炒菜', 'normal'),
])
def test_short_affirmative_sufficiency_preserves_polarity_and_conflict(quote, expected):
    assert quoted_cooking_minimum(quote) == expected


def test_recorded_nested_source_bullets_retain_numbered_card_scope_not_monthly_inference():
    tools, rows = fixture([('义顺846店屋楼上', '小房600/月，空调普通房单人900。'),
                           ('Braddell View公寓', '小房980/月，普通房1180。')])
    reply = ('1. **义顺846店屋楼上**\n'
             '   - 小房：广告月租$600。\n'
             '   - 空调普通房：单人报价900，周期待确认。\n'
             '2. **Braddell View公寓**\n'
             '   - 小房：广告月租$980。\n'
             '   - 普通房：广告报价1180，周期待确认。')
    check(reply, tools, rows)
    with pytest.raises(ValueError, match='900/month is not a coherent'):
        check(reply.replace('报价900，周期待确认', '月租900'), tools, rows)


@pytest.mark.parametrize('bullet', ['- ', '* ', '• '])
def test_new_sibling_bullet_must_not_inherit_previous_numbered_ad(bullet):
    tools, rows = fixture([('Alpha House', '普通房1100/月。'), ('Beta House', '普通房报价1100。')])
    with pytest.raises(ValueError, match='ambiguous listing scope'):
        check('1. Alpha House\n   - 普通房1100/月。\n' + bullet + '普通房1100/月。', tools, rows)

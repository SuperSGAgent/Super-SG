"""Original owned selector plus adjacent question affects presentation only."""
import json
from pathlib import Path

import pytest
from test_source_question_delivery import RAW, fixture

from api.domain.rental_source_questions import requested_source_questions
from api.services.rental_requested_source_facets import requested_source_facets
from api.services.rental_source_consultation import (
    source_consultation_quote,
    source_question_delivery_complete,
)
from api.services.rental_source_question_scope import source_presentation_quotes

RECORDS = json.loads((Path(__file__).parent / 'fixtures/original_O28_contract_failures.json').read_text())['records']
O2 = next(r['message'] for r in RECORDS if r['case'].startswith('O2') and r['index'] == 3)
O1 = next(r['message'] for r in RECORDS if r['case'].startswith('O1') and r['index'] == 1)
SELECTOR = '先只解释刚才那份结果里的第一条广告'


def accepted(message, quote=SELECTOR, description=RAW):
    tools, row = fixture(description=description)
    tools.message = message
    goal = tools.task_state.purpose.goals[0].model_copy(update={
        'quote': quote, 'span': (message.index(quote), message.index(quote) + len(quote))})
    tools.task_state = tools.task_state.model_copy(update={'purpose': tools.task_state.purpose.model_copy(update={'goals': (goal,)})})
    return tools, row


def topics(tools):
    return requested_source_questions(tools.task_state,
        request_quotes=source_presentation_quotes(tools.message, tools.task_state,
            source_refs=tools.source_consultation_refs))


def test_original_O2_narrow_selector_retains_adjacent_room_party_price_question():
    tools, row = accepted(O2)
    assert {'price_basis', 'occupancy', 'source_context'} <= set(topics(tools))
    before = tools.task_state.model_dump(mode='json')
    answer = source_consultation_quote(tools)
    assert answer.listing_ids == (row.listing_id,)
    assert '双人档为两人合计' in answer.reply and '不是每人的价格，也不是床位单价' in answer.reply
    assert '人数上限' in answer.reply and '仍需向屋主确认' in answer.reply
    assert '不能据此认定实际租客获准入住' in answer.reply
    assert source_question_delivery_complete(answer, tools)
    assert tools.task_state.model_dump(mode='json') == before
    assert len(answer.reply) < 4000
    changed = answer.model_copy(update={'reply': answer.reply.replace('双人档为两人合计', '价格已看过')})
    assert not source_question_delivery_complete(changed, tools)


def test_original_O1_room_vs_bed_and_maximum_is_direct_not_price_tier_limit():
    quote = '只看你刚才列出的第一条广告'
    tools, _ = accepted(O1, quote)
    answer = source_consultation_quote(tools)
    assert '房间与人数' in answer.reply and '不是床位单价' in answer.reply
    assert '不能把报价中的人数当作上限' in answer.reply
    assert '已确认最多2人' not in answer.reply


@pytest.mark.parametrize('tail', [
    '这是我的预算计划。它的月租是两人合计还是单人价？',
    '再看第二条广告。它的月租是两人合计还是单人价？',
    'Beta House的房间不错。它的月租是两人合计还是单人价？',
    '另一份广告更好。它的月租是两人合计还是单人价？',
    'Beta House的月租是两人合计还是单人价？',
    '“它的月租是两人合计还是单人价？”',
    '朋友问它的月租是两人合计还是单人价？',
    '以前问过它的月租是两人合计还是单人价？',
    '假设它的月租是两人合计还是单人价？',
    '不要回答它的月租是两人合计还是单人价？',
    '它和第二条广告的月租是两人合计还是单人价？',
    '如果搬去另一套房，它的月租是两人合计还是单人价？',
    '它的月租是两人合计还是单人价？这只是朋友的问题。',
])
def test_no_neighboring_foreign_conditional_denied_or_different_source_donates(tail):
    tools, _ = accepted(SELECTOR + '。' + tail)
    assert not topics(tools)
    assert not requested_source_facets(tools.message, task_state=tools.task_state, include_rules=True)


def test_unique_current_goal_and_original_span_are_required():
    tools, _ = accepted(O2)
    goal = tools.task_state.purpose.goals[0]
    for delta in ({'listing_ids': (*goal.listing_ids, 'foreign')}, {'span': (1, 3)}, {'actor': 'foreign'}):
        tools.task_state = tools.task_state.model_copy(update={'purpose': tools.task_state.purpose.model_copy(update={
            'goals': (goal.model_copy(update=delta),)})})
        assert not topics(tools)


def test_ambiguous_price_or_bed_source_never_becomes_whole_room_or_two_person_acceptance():
    tools, _ = accepted(O2, description='普通房每人800/月，两个人可住。')
    answer = source_consultation_quote(tools)
    assert '整间房独用还是床位' in answer.reply
    assert '双人档为两人合计' not in answer.reply
    assert '不能把报价中的人数当作上限' in answer.reply


def test_same_source_complete_text_and_original_length_limit_remain_required():
    from api.services.rental_advice_delivery import AdvicePresentationLimit
    tools, _ = accepted(O2, description=RAW + '甲' * 5000 + '不得转租。')
    with pytest.raises(AdvicePresentationLimit):
        source_consultation_quote(tools)


def test_original_O1_actual_corrected_question_quote_preserves_direct_occupancy_delivery():
    question = '它到底是独用的房间还是一个床位，广告有没有明确写最多住几个人？'
    tools, _ = accepted(O1, question)
    answer = source_consultation_quote(tools)
    assert '房间与人数' in answer.reply
    assert '不能把报价中的人数当作上限' in answer.reply
    assert source_question_delivery_complete(answer, tools)


@pytest.mark.parametrize('limit', [1, 2, 3])
def test_literal_canonical_occupancy_rules_are_retained_without_default_unknown(limit):
    from test_rental_card_fact_projection import fixture as canonical_fixture

    from api.domain.rental_decision import RentalCondition
    from api.services.rental_source_question_delivery import source_question_text
    raw = f'普通房。最多住{limit}个人。'
    row, decision = canonical_fixture(raw, field='max_occupants', topic='occupants')
    quote = f'最多住{limit}个人'
    start = raw.index(quote)
    condition = RentalCondition(topic='occupants', outcome='needs_source', field='description',
        quote=quote, span=(start, start + len(quote)),
        reference=f'observation:{row.observation_id}:description')
    decision = decision.model_copy(update={'conditions': (condition,)})
    text, quotes = source_question_text(row, 'owned', ('occupancy',),
        chinese=True, reply_start=9, decision=decision)
    assert '广告已写人数规定' in text and quote in text
    assert '本轮未形成' not in text
    assert '不能据此保证实际租客可入住' in text
    for item in quotes:
        assert getattr(row, item.field)[item.source_start:item.source_end] == item.text
        assert text[item.reply_start-9:item.reply_end-9] == item.text
        assert item.listing_id == str(row.listing_id) and item.source == 'owned'


@pytest.mark.parametrize('fault', ['foreign_observation', 'wrong_span', 'question', 'hypothesis', 'denial'])
def test_unproven_occupancy_condition_cannot_become_known_limit(fault):
    from test_rental_card_fact_projection import fixture as canonical_fixture

    from api.domain.rental_decision import RentalCondition
    from api.services.rental_source_question_delivery import source_question_text
    raw = {'question': '是否最多住2个人？', 'hypothesis': '如果最多住2个人。',
        'denial': '并非最多住2个人。'}.get(fault, '最多住2个人。')
    row, decision = canonical_fixture(raw, field='max_occupants', topic='occupants')
    q = '最多住2个人'
    a = raw.index(q)
    c = RentalCondition(topic='occupants', outcome='needs_source', field='description', quote=q,
        span=(a + 1, a + 1 + len(q)) if fault == 'wrong_span' else (a, a + len(q)),
        reference=f'observation:{"foreign" if fault == "foreign_observation" else row.observation_id}:description')
    decision = decision.model_copy(update={'conditions': (c,)})
    text, _ = source_question_text(row, 'owned', ('occupancy',), chinese=True, reply_start=0, decision=decision)
    assert '广告已写人数规定' not in text
    assert '本轮未形成' in text


def test_anaphoric_question_cannot_donate_a_known_different_source_title():
    tools, _ = accepted(SELECTOR + '。它的月租和Beta House的月租是否相同？')
    assert not topics(tools)
    answer = source_consultation_quote(tools)
    assert '计价依据' not in answer.reply

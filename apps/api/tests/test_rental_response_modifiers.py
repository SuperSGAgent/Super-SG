"""Compositional response modifiers retain original authority and modality."""
import pytest

from api.domain.rental_followthrough import (
    has_unbound_conditional_scope,
    rental_search_control,
    valid_response_request_quote,
)


@pytest.mark.parametrize('modifier', ['直接', '简要地', '简单', '详细地', '清楚地', '如实', '坦白地', '顺便', '另外', '此外'])
@pytest.mark.parametrize('verb', ['解释', '解釋', '说明', '說明', '说清楚', '說清楚', '讲讲', '告诉我', '告訴我', '问我', '問我', '回答', '比较', '比較', '对比', '核对', '核查'])
def test_chinese_output_modifier_preserves_owned_response_verb(modifier, verb):
    act = f'就请{modifier}{verb}缺失的资料'
    message = '如果资料不足，' + act + '。'
    assert valid_response_request_quote(message, message)
    assert valid_response_request_quote(act, message)
    assert valid_response_request_quote(verb + '缺失的资料', message)
    assert not has_unbound_conditional_scope(message)
    assert rental_search_control(message) is None
    for prefix in ('不要', '广告写', '朋友说'):
        denied = '如果资料不足，' + prefix + act + '。'
        assert not valid_response_request_quote(act, denied)
    quoted = '如果资料不足，“' + act + '”。'
    assert not valid_response_request_quote(act, quoted)


@pytest.mark.parametrize('modifier', ['directly', 'briefly', 'simply', 'clearly', 'honestly', 'also', 'additionally', 'in detail'])
@pytest.mark.parametrize('verb', ['explain', 'clarify', 'tell me', 'ask', 'answer', 'compare', 'check'])
def test_english_output_modifier_preserves_owned_response_verb(modifier, verb):
    act = f'then please {modifier} {verb} the missing information'
    message = 'If the evidence is incomplete, ' + act + '.'
    assert valid_response_request_quote(message, message)
    assert valid_response_request_quote(act, message)
    assert valid_response_request_quote(verb + ' the missing information', message)
    assert not has_unbound_conditional_scope(message)
    assert rental_search_control(message) is None
    for prefix in ('do not ', 'The ad says ', 'A friend asks '):
        # Denial is adjacent to the modified response, not a new command.
        denied = 'If the evidence is incomplete, ' + prefix + modifier + ' ' + verb + ' the missing information.'
        assert not valid_response_request_quote(verb + ' the missing information', denied)
    quoted = 'If the evidence is incomplete, "' + act + '".'
    assert not valid_response_request_quote(act, quoted)


@pytest.mark.parametrize('message', [
    '如果预算1800，就直接告诉我合适的房源。',
    '如果两个人入住，就简要说明合适的房源。',
    '如果房源允许炒菜，就详细解释为什么选择它。',
    'If my budget is 1800, directly tell me the suitable options.',
    'If two people move in, briefly explain the options.',
    'If the room allows cooking, clearly explain why it fits.',
])
def test_output_modifier_does_not_admit_business_world_conditions(message):
    assert has_unbound_conditional_scope(message)
    assert not valid_response_request_quote(message, message)


@pytest.mark.parametrize('message', [
    '预算500然后直接问我什么信息有帮助',
    '预算500然后简要解释为什么',
    'My budget is 500 then directly ask what information would help',
    'My budget is 500 then briefly explain why',
])
def test_modified_later_question_does_not_reclassify_earlier_declaration(message):
    assert not valid_response_request_quote(message, message)


def test_exact_continued_comparison_communication_modifier():
    message = '35分钟偏好不变，继续比较；如果资料不足，就直接告诉我差在哪。'
    assert not has_unbound_conditional_scope(message)
    for quote in ('如果资料不足，就直接告诉我差在哪。', '就直接告诉我差在哪', '告诉我差在哪'):
        assert valid_response_request_quote(quote, message)
    assert not valid_response_request_quote('资料不足', message)


@pytest.mark.parametrize('message', [
    '35分钟偏好不变，继续比较；如果资料不足，就直接告诉我差在哪。',
    '继续比较，只比较两套；如果资料不足，就简要说明缺少什么。',
    'Continue comparing only two options. If evidence is incomplete, briefly explain what is missing.',
])
def test_modified_response_keeps_current_routes_and_total_two_source_fence(message):
    from test_continued_comparison_goal import pending_fixture

    from api.services.conversation_agent import bind_execution_evidence, validate_answer
    from api.services.rental_advice_delivery import source_advice_projection

    tools, row, other = pending_fixture()
    tools.message = message
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    assert projection and projection.compared_alternative_ids == (other.listing_id,)
    answer = bind_execution_evidence(projection.answer, tools)
    validate_answer(answer, tools)
    assert answer.listing_ids == (row.listing_id,)
    assert len(answer.listing_ids) + len(projection.compared_alternative_ids) == 2
    assert len(answer.travel_references) == 2
    assert max(ref.minutes for ref in answer.travel_references) == 54
    if message.startswith('Continue'):
        assert 'different party size' in answer.reply and 'not suitable-home recommendations' in answer.reply
    else:
        assert '其他入住人数' in answer.reply and '不是适合你的房源推荐' in answer.reply
    assert '当前有效参考行程仍待核实' not in answer.reply


@pytest.mark.parametrize('message', [
    '为什么保留这套？如果资料不足，就直接问我一个有帮助的问题。',
    'Why retain this option? If evidence is incomplete, briefly ask one useful screening question.',
])
def test_modified_communication_retains_owned_why_and_question_without_new_execution(message):
    from test_rental_advice_delivery import fixture

    from api.services.conversation_agent import bind_execution_evidence, validate_answer
    from api.services.rental_advice_delivery import source_bound_advice

    tools, row, _ = fixture()
    tools.message = message
    answer = source_bound_advice(tools, listing_ids=(row.listing_id,))
    assert answer is not None and answer.travel_references
    bound = bind_execution_evidence(answer, tools)
    validate_answer(bound, tools)
    assert bound.listing_ids == (row.listing_id,)


@pytest.mark.parametrize('message,quote', [
    ('不要直接告诉我为什么', '告诉我为什么'),
    ('不用简要解释为什么', '解释为什么'),
    ('不是要详细说明为什么', '说明为什么'),
    ('Do not directly tell me why', 'tell me why'),
    ('I am not asking you to briefly explain why', 'explain why'),
    ('The ad says directly tell me why', 'tell me why'),
    ('朋友说直接告诉我为什么', '告诉我为什么'),
    ('“直接告诉我为什么”', '告诉我为什么'),
])
def test_modified_negative_reported_and_quoted_questions_keep_full_original_scope(message, quote):
    assert not valid_response_request_quote(message, message)
    assert not valid_response_request_quote(quote, message)

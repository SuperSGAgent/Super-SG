"""Original M40 narrow proposal must not erase adjacent owned fee questions."""
from copy import deepcopy

import pytest
from test_adjacent_source_question_delivery import accepted, topics
from test_conditional_source_content_response import CONDITION, FRAME, ORIGINAL
from test_source_question_delivery import RAW

from api.services.rental_source_consultation import (
    source_consultation_quote,
    source_question_delivery_complete,
)

QUOTE = '哪些是广告原文已经写明的，哪些还需要问屋主？'
EXPECTED = {'deposit', 'cleaning_fee', 'electricity', 'water', 'source_context'}


def test_original_single_source_goal_retains_complete_adjacent_content_condition():
    tools, row = accepted(ORIGINAL, QUOTE, description=RAW)
    before = deepcopy(tools.task_state.model_dump())
    assert set(topics(tools)) == EXPECTED
    answer = source_consultation_quote(tools)
    assert answer.listing_ids == (row.listing_id,)
    assert '电费：广告文本已写' in answer.reply and '不是固定总价' in answer.reply
    for label in ['押金', '清洁费', '水费']:
        assert label + '：本轮读到的广告文本未明确' in answer.reply
    assert '通常待询问的项目' in answer.reply and '本轮没有联系任何人' in answer.reply
    assert source_question_delivery_complete(answer, tools)
    assert tools.task_state.model_dump() == before


@pytest.mark.parametrize('fault', ['raw_excerpt_only', 'omitted_deposit', 'invented_fee'])
def test_same_coverage_rejects_excerpt_or_missing_or_invented_delivery(fault):
    tools, _ = accepted(ORIGINAL, QUOTE)
    answer = source_consultation_quote(tools)
    if fault == 'raw_excerpt_only':
        reply = '以下是广告原文节选：' + RAW[:700]
    elif fault == 'omitted_deposit':
        reply = answer.reply.replace('押金：本轮读到的广告文本未明确', '费用：本轮读到的广告文本未明确')
    else:
        reply = answer.reply + '押金确定为500新币。'
    assert not source_question_delivery_complete(answer.model_copy(update={'reply': reply}), tools)


@pytest.mark.parametrize('tail', [
    '朋友说：' + CONDITION,
    '我以前问过：' + CONDITION,
    '假设朋友问：' + CONDITION,
    '“' + CONDITION + '”',
    CONDITION + '，这只是例句',
    CONDITION + '，这是朋友说的',
    '如果出现清洁费，不要区分已写明的金额和通常需要询问的项目',
    '如果两个人入住，请区分押金和清洁费的已知与未知',
    '如果预算变成1800，请区分押金和清洁费的已知与未知',
    '如果搬去另一套房，请区分押金和清洁费的已知与未知',
    '我们换个话题。' + CONDITION,
    '再看第二条广告。' + CONDITION,
    '如果另一条广告写明押金，请区分已写明的金额和通常需要询问的项目',
    '如果广告出现第二条广告的押金，请区分已写明的金额和通常需要询问的项目',
    '如果广告出现Beta House的押金，请区分已写明的金额和通常需要询问的项目',
])
def test_conditional_presentation_cannot_borrow_other_scope(tail):
    tools, _ = accepted(FRAME + tail + '。', QUOTE)
    assert not topics(tools)


@pytest.mark.parametrize('delta', [{'actor': 'foreign'}, {'span': (0, 2)},
    {'listing_ids': ('other', 'another')}])
def test_conditional_presentation_requires_one_current_original_owned_goal(delta):
    tools, _ = accepted(ORIGINAL, QUOTE)
    goal = tools.task_state.purpose.goals[0].model_copy(update=delta)
    tools.task_state = tools.task_state.model_copy(update={
        'purpose': tools.task_state.purpose.model_copy(update={'goals': (goal,)})})
    assert not topics(tools)


def test_presentation_does_not_create_a_read_from_only_a_conditional_occurrence():
    tools, _ = accepted(ORIGINAL, QUOTE)
    tools.observations.clear()
    assert set(topics(tools)) == EXPECTED
    assert source_consultation_quote(tools) is None


@pytest.mark.parametrize('response', [
    '请解释这个词的意思', '请说明这个词有几个汉字', '请回答三加五是多少',
    '请区分已写明的金额和通常需要询问的项目，然后解释三加五',
])
def test_owned_communication_is_not_proof_the_fee_renderer_answers_its_predicate(response):
    tools, _ = accepted(FRAME + '如果广告出现押金，' + response + '。', QUOTE)
    assert not topics(tools)
    answer = source_consultation_quote(tools)
    assert not source_question_delivery_complete(answer, tools)
    assert '尚未答复' in answer.reply
    from api.services.rental_source_consultation import validate_consultation_delivery
    validate_consultation_delivery(answer, tools)
    with pytest.raises(ValueError):
        validate_consultation_delivery(answer.model_copy(update={
            'reply': answer.reply.replace('你另外要求的说明本轮尚未答复，以上原文节选不能替代完整回答。', '')}), tools)


def test_unknown_topic_conjunct_cannot_borrow_recognized_fee_topic():
    tools, _ = accepted(FRAME + '如果广告出现押金和电器品牌，请区分已写明的金额和通常需要询问的项目。', QUOTE)
    assert not topics(tools)
    assert not source_question_delivery_complete(source_consultation_quote(tools), tools)


@pytest.mark.parametrize('condition,response,expected', [
    ('原文中出现水费和电费', '请区分已写明的金额和需询问的项目', {'water', 'electricity', 'source_context'}),
    ('广告里提及押金', '请把已经知道的和仍需向房东确认的部分分开', {'deposit', 'source_context'}),
])
def test_other_closed_known_unknown_predicates_share_the_existing_renderer(condition, response, expected):
    tools, _ = accepted(FRAME + '如果' + condition + '，' + response + '。', QUOTE)
    assert set(topics(tools)) == expected
    assert source_question_delivery_complete(source_consultation_quote(tools), tools)


def two_goal_tools(message=ORIGINAL, quote=CONDITION, occurrence=None):
    from api.domain.rental_progressive import bind_task_proposal_v2
    from api.services.rental_task_lifecycle import reconcile_goal_scope
    tools, row = accepted(message, QUOTE)
    tools.user_id = tools.task_state.owner_id
    tools.historical_listing_ids = {row.listing_id}
    tools.source_consultation_refs = ({'listing_id': str(row.listing_id), 'title': row.title,
        'display_sequence': '1', 'latest_turn_sequence': '1',
        'previously_selected': 'true', 'presentation_role': 'selected'},)
    proposal = {'version': 'rental-task-context-v2', 'control': 'unchanged', 'goals': [
        {'kind': 'source_inspection', 'actor': 'current_user', 'modality': 'request',
         'quote': QUOTE, 'listing_ids': [str(row.listing_id)], 'original_text': True},
        {'kind': 'explanation', 'actor': 'current_user', 'modality': 'request',
         'quote': quote, 'listing_ids': [str(row.listing_id)]}]}
    if occurrence is not None:
        proposal['goals'][1]['occurrence'] = occurrence
    purpose, scope = reconcile_goal_scope(tools, bind_task_proposal_v2(proposal, message=message))
    assert scope == {str(row.listing_id)} and len(purpose.goals) == 2
    tools.task_state = tools.task_state.model_copy(update={'purpose': purpose})
    return tools, purpose.goals[1]


@pytest.mark.parametrize('quote', [CONDITION, CONDITION + '。',
    '请区分已写明的金额和通常需要询问的项目。',
    '请区分已写明的金额和通常需要询问的项目',
    '区分已写明的金额和通常需要询问的项目', '请区分已写明的金额'])
def test_same_original_explicit_explanation_has_complete_canonical_proof(quote):
    from api.services.rental_source_consultation import (
        source_explanation_delivery_complete,
    )
    tools, goal = two_goal_tools(quote=quote)
    answer = source_consultation_quote(tools)
    assert source_question_delivery_complete(answer, tools)
    assert source_explanation_delivery_complete(answer, tools, goal)


@pytest.mark.parametrize('fault', ['wrong_id', 'wrong_span', 'missing_span', 'foreign_actor', 'missing_fee',
    'invented_fee', 'no_citation', 'no_listing'])
def test_explicit_conditional_explanation_cannot_borrow_incomplete_or_wrong_proof(fault):
    from api.services.rental_source_consultation import (
        source_explanation_delivery_complete,
    )
    tools, goal = two_goal_tools()
    answer = source_consultation_quote(tools)
    if fault == 'wrong_id':
        goal = goal.model_copy(update={'listing_ids': ('other',)})
    elif fault == 'wrong_span':
        goal = goal.model_copy(update={'span': (0, 2)})
    elif fault == 'missing_span':
        goal = goal.model_copy(update={'span': None})
    elif fault == 'foreign_actor':
        goal = goal.model_copy(update={'actor': 'foreign'})
    elif fault == 'missing_fee':
        answer = answer.model_copy(update={'reply': answer.reply.replace('押金：', '项目：')})
    elif fault == 'invented_fee':
        answer = answer.model_copy(update={'reply': answer.reply + '押金确定500新币。'})
    elif fault == 'no_citation':
        answer = answer.model_copy(update={'citations': ()})
    else:
        answer = answer.model_copy(update={'listing_ids': ()})
    assert not source_explanation_delivery_complete(answer, tools, goal)


@pytest.mark.parametrize('response', ['请解释这个词的意思', '请说明这个词有几个汉字', '请回答三加五是多少'])
def test_explicit_other_content_explanation_remains_incomplete(response):
    from api.services.rental_source_consultation import (
        source_explanation_delivery_complete,
    )
    quote = '如果广告出现押金，' + response
    tools, goal = two_goal_tools(FRAME + quote + '。', quote)
    assert not source_explanation_delivery_complete(source_consultation_quote(tools), tools, goal)


@pytest.mark.parametrize('condition', [
    '如果广告出现押金和电器品牌，请区分已写明的金额和通常需要询问的项目',
    '如果广告出现押金，请区分已写明的金额和通常需要询问的项目，然后解释三加五',
])
def test_clipped_request_pointer_cannot_hide_unknown_full_envelope(condition):
    from api.services.rental_source_consultation import (
        source_explanation_delivery_complete,
    )
    tools, goal = two_goal_tools(FRAME + condition + '。', '请区分已写明的金额')
    answer = source_consultation_quote(tools)
    assert not source_question_delivery_complete(answer, tools)
    assert not source_explanation_delivery_complete(answer, tools, goal)


def test_nominal_fragment_is_not_a_request_pointer():
    from api.domain.rental_progressive import TaskProposalBindingError
    with pytest.raises(TaskProposalBindingError, match='PURPOSE_NOT_CURRENT_USER_REQUEST'):
        two_goal_tools(quote='已写明的金额和通常需要询问的项目')


def test_identical_envelope_text_elsewhere_cannot_borrow_the_owned_occurrence():
    from api.domain.rental_followthrough import current_response_occurrence
    from api.services.rental_source_consultation import (
        source_explanation_delivery_complete,
    )
    from api.services.rental_source_question_scope import source_presentation_coverage
    condition = '如果广告出现押金，请区分已写明的金额和通常需要询问的项目'
    message = FRAME + condition + '。我们换个话题。' + condition + '。'
    tools, goal = two_goal_tools(message, condition, occurrence=0)
    answer = source_consultation_quote(tools)
    assert source_explanation_delivery_complete(answer, tools, goal)
    later = message.rindex(condition)
    span = (later, later + len(condition))
    assert current_response_occurrence(message, condition, span) is not None
    coverage = source_presentation_coverage(message, tools.task_state,
        source_refs=tools.source_consultation_refs)
    assert coverage.content_response_spans == (goal.span,) and span not in coverage.content_response_spans
    assert not source_explanation_delivery_complete(answer, tools, goal.model_copy(update={'span': span}))


def source_only_tools(message, quotes, *, allow_normalization=False):
    from api.domain.rental_progressive import bind_task_proposal_v2
    from api.services.rental_task_lifecycle import reconcile_goal_scope
    tools, row = accepted(message, QUOTE)
    tools.user_id = tools.task_state.owner_id
    tools.historical_listing_ids = {row.listing_id}
    tools.source_consultation_refs = ({'listing_id': str(row.listing_id), 'title': row.title,
        'display_sequence': '1', 'latest_turn_sequence': '1',
        'previously_selected': 'true', 'presentation_role': 'selected'},)
    proposal = {'version': 'rental-task-context-v2', 'control': 'unchanged', 'goals': [
        {'kind': 'source_inspection', 'actor': 'current_user', 'modality': 'request',
         'quote': quote, 'listing_ids': [str(row.listing_id)], 'original_text': True} for quote in quotes]}
    purpose, scope = reconcile_goal_scope(tools, bind_task_proposal_v2(proposal, message=message))
    assert scope == {str(row.listing_id)}
    if not allow_normalization:
        assert len(purpose.goals) == len(quotes)
    tools.task_state = tools.task_state.model_copy(update={'purpose': purpose})
    return tools


@pytest.mark.parametrize('shape', ['adjacent', 'whole', 'two_source_goals'])
@pytest.mark.parametrize('condition,supported', [
    ('如果广告出现押金，请区分已写明的金额和通常需要询问的项目', True),
    ('如果广告出现押金和电器品牌，请区分已写明的金额和通常需要询问的项目', False),
    ('如果广告出现押金，请区分已写明的金额和通常需要询问的项目，然后解释三加五', False),
    ('如果广告出现押金，请回答三加五是多少', False),
])
def test_every_accepted_source_goal_representation_consumes_full_condition(shape, condition, supported):
    from api.services.rental_source_consultation import validate_consultation_delivery
    from api.services.rental_source_question_scope import source_presentation_coverage
    quotes = [QUOTE] if shape == 'adjacent' else [condition]
    if shape == 'two_source_goals':
        quotes = [QUOTE, condition]
    tools = source_only_tools(FRAME + condition + '。', quotes)
    coverage = source_presentation_coverage(tools.message, tools.task_state,
        source_refs=tools.source_consultation_refs)
    answer = source_consultation_quote(tools)
    assert source_question_delivery_complete(answer, tools) is supported
    assert bool(coverage.pending_response_quotes) is not supported
    assert ('尚未答复' in answer.reply) is not supported
    if not supported:
        assert not topics(tools)
    else:
        assert {'deposit', 'source_context'} <= set(topics(tools))
    validate_consultation_delivery(answer, tools)


def test_base_full_supported_condition_cannot_hide_its_next_owned_unsupported_request():
    good = '如果广告出现押金，请区分已写明的金额和通常需要询问的项目'
    bad = '如果广告出现押金，请回答三加五是多少'
    tools = source_only_tools(FRAME + good + '。' + bad + '。', [good])
    answer = source_consultation_quote(tools)
    assert '尚未答复' in answer.reply
    assert not source_question_delivery_complete(answer, tools)


@pytest.mark.parametrize('response', ['请解释这个词的意思', '请说明这个词有几个汉字'])
def test_existing_source_kind_normalization_does_not_erase_pending_current_request(response):
    condition = '如果广告出现押金，' + response
    message = FRAME + condition + '。'
    # These are not independently admitted source reads under the existing
    # resolver. Preserve that refusal, not a new source permission.
    with pytest.raises(ValueError, match='TASK.SOURCE_SCOPE_NOT_BOUND'):
        source_only_tools(message, [condition])
    # The redundant typed source goal is normalized away beside the real read;
    # the original current request must nevertheless remain visibly incomplete.
    tools = source_only_tools(message, [QUOTE, condition], allow_normalization=True)
    assert len(tools.task_state.purpose.goals) == 1
    assert tools.task_state.purpose.goals[0].quote == QUOTE
    answer = source_consultation_quote(tools)
    assert '尚未答复' in answer.reply
    assert not source_question_delivery_complete(answer, tools)

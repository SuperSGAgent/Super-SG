"""A source-content contingency is communication, not a rental-world grant."""
import pytest

from api.domain.rental_followthrough import (
    current_response_occurrence,
    rental_search_control,
)
from api.domain.rental_progressive import (
    TaskProposalBindingError,
    bind_task_proposal_v2,
)
from api.domain.rental_selection import current_user_request_occurrence

ORIGINAL = (
    '关于刚才这套，哪些是广告原文已经写明的，哪些还需要问屋主？'
    '如果出现清洁费、押金或水电费，请区分已写明的金额和通常需要询问的项目。'
    '这一轮只解释已有依据，不要帮我们联系任何人，也不要找新广告。'
)
FRAME = ORIGINAL[:29]
CONDITION = ORIGINAL[29:63]
LISTING = 'a42cdc30-44e1-452b-a603-e85700480af2'


def span(message, quote, occurrence=0):
    import re
    return tuple(re.finditer(re.escape(quote), message))[occurrence].span()


def test_complete_original_conditional_source_explanation_proposal():
    result = bind_task_proposal_v2({
        'version': 'rental-task-context-v2', 'control': 'unchanged', 'goals': [
            {'kind': 'source_inspection', 'actor': 'current_user', 'modality': 'request',
             'quote': '哪些是广告原文已经写明的，哪些还需要问屋主？',
             'listing_ids': [LISTING], 'original_text': True},
            {'kind': 'explanation', 'actor': 'current_user', 'modality': 'request',
             'quote': CONDITION, 'listing_ids': [LISTING]},
        ]}, message=ORIGINAL)
    assert result.goals[1].span == (29, 63)
    assert result.goals[1].listing_ids == (LISTING,)
    assert result.control == 'unchanged'


@pytest.mark.parametrize('quote', [CONDITION, '请区分已写明的金额和通常需要询问的项目'])
def test_original_condition_keeps_exact_owned_communication_without_execution(quote):
    proof = current_response_occurrence(ORIGINAL, quote, span(ORIGINAL, quote))
    assert proof is not None and proof.authority == 'current_communication_only'
    assert not current_user_request_occurrence(ORIGINAL, quote, span(ORIGINAL, quote))
    assert rental_search_control(ORIGINAL) != 'resume'
    assert current_response_occurrence(ORIGINAL, '出现清洁费', span(ORIGINAL, '出现清洁费')) is None


@pytest.mark.parametrize('message', [
    CONDITION + '。',  # Bare occurrence without the owned adjacent source frame.
    '广告很多。' + CONDITION + '。',
    FRAME + '我们换个话题。' + CONDITION + '。',
    '朋友说：' + FRAME + CONDITION + '。',
    FRAME + '朋友说：' + CONDITION + '。',
    FRAME + '“' + CONDITION + '”。',
    FRAME + CONDITION + '，这只是例句。',
    FRAME + CONDITION + '，这是朋友说的。',
    FRAME + '如果预算变成1800，请区分已写明的金额和通常需要询问的项目。',
    FRAME + '如果两个人入住，请区分已写明的金额和通常需要询问的项目。',
    FRAME + '如果房东允许做饭，请区分已写明的金额和通常需要询问的项目。',
    FRAME + '如果我以后问起，请区分已写明的金额和通常需要询问的项目。',
    FRAME + '如果出现清洁费，不要区分已写明的金额和通常需要询问的项目。',
])
def test_source_mention_condition_cannot_borrow_foreign_denied_or_world_scope(message):
    quote = '区分已写明的金额和通常需要询问的项目'
    assert current_response_occurrence(message, quote, span(message, quote)) is None


def test_repeated_response_binds_only_its_actual_positive_occurrence():
    message = ORIGINAL + FRAME + '如果出现清洁费，不要区分已写明的金额和通常需要询问的项目。'
    quote = '区分已写明的金额和通常需要询问的项目'
    assert current_response_occurrence(message, quote, span(message, quote, 0)) is not None
    assert current_response_occurrence(message, quote, span(message, quote, 1)) is None


@pytest.mark.parametrize('subject,mention,topic', [
    ('原文中', '出现', '家具'),
    ('广告里', '提及', '入住时间'),
    ('来源中', '写明', '电器品牌'),
])
def test_explicit_content_subject_is_not_a_fee_keyword_classifier(subject, mention, topic):
    message = f'如果{subject}{mention}{topic}，请区分已经写明的内容和未知项。'
    assert current_response_occurrence(message, message, (0, len(message))) is not None
    assert not current_user_request_occurrence(message, message, (0, len(message)))
    for prefix in ('朋友说：', '广告写：', '这只是例句：'):
        reported = prefix + message
        assert current_response_occurrence(reported, message, span(reported, message)) is None


@pytest.mark.parametrize('message', [
    'Do not distinguish stated amounts from unknown fees.',
    'A friend says distinguish stated amounts from unknown fees.',
    '"Distinguish stated amounts from unknown fees."',
])
def test_distinguish_denial_and_attribution_keep_full_english_scope(message):
    import re
    found = re.search('distinguish.*', message, re.IGNORECASE)
    assert current_response_occurrence(message, found.group(), found.span()) is None


@pytest.mark.parametrize('kind', ['needs', 'personal_comparison', 'source_browse', 'owned_comparison', 'journey'])
def test_content_communication_does_not_grant_other_goal_kinds(kind):
    goal = {'kind': kind, 'actor': 'current_user', 'modality': 'request', 'quote': CONDITION}
    if kind == 'owned_comparison':
        goal['listing_ids'] = [LISTING]
    if kind == 'journey':
        goal['journey_detail'] = 'duration'
    with pytest.raises(TaskProposalBindingError, match='TASK.PURPOSE_NOT_CURRENT_USER_REQUEST'):
        bind_task_proposal_v2({'version': 'rental-task-context-v2', 'control': 'unchanged',
            'goals': [goal]}, message=ORIGINAL)

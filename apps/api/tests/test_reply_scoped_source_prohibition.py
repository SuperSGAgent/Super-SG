"""Current-answer restrictions cannot pause durable rental work or resume it."""

import pytest

from api.domain.rental_followthrough import rental_search_control

SOURCE_FEES_MESSAGE = (
    '关于刚才这套，哪些是广告原文已经写明的，哪些还需要问屋主？'
    '如果出现清洁费、押金或水电费，请区分已写明的金额和通常需要询问的项目。'
    '这一轮只解释已有依据，不要帮我们联系任何人，也不要找新广告。'
)


@pytest.mark.parametrize('marker', ['这一轮', '这轮', '本轮'])
def test_source_explanation_restriction_does_not_change_durable_control(marker):
    message = SOURCE_FEES_MESSAGE.replace('这一轮', marker)
    # None also cannot lift an existing pause: it is not resume authority.
    assert rental_search_control(message) is None


@pytest.mark.parametrize('directive', ['暂停找房。', '请保持暂停。', '先停止搜索。'])
def test_explicit_durable_pause_survives_reply_limited_source_work(directive):
    assert rental_search_control(directive + SOURCE_FEES_MESSAGE) == 'pause'


@pytest.mark.parametrize('message', [
    '广告写着：“这一轮只解释已有依据，也不要找新广告”。',
    '假如我说“这一轮只解释已有依据，也不要找新广告”，是什么意思？',
    '以前我说过“这一轮只解释已有依据，也不要找新广告”。',
])
def test_reply_scope_marker_does_not_bypass_source_or_modality_fences(message):
    assert rental_search_control(message) is None


def test_unscoped_genuine_stop_and_current_resume_stay_distinct():
    assert rental_search_control('先别找新房。') == 'pause'
    assert rental_search_control('现在继续找房。') == 'resume'


@pytest.mark.parametrize('earlier', [
    '广告写着“这一轮只解释已有依据”。',
    '假如我说“这一轮只解释已有依据”，那只是例子。',
    '我以前说过“这一轮只解释已有依据”。',
])
def test_noncurrent_marker_cannot_cancel_an_independent_current_stop(earlier):
    assert rental_search_control(earlier + '现在先别找新房。') == 'pause'

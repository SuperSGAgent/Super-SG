"""Original C41 failed proposal; current complete consent, never a clipped grant."""
import json
from pathlib import Path

import pytest

from api.domain.rental_followthrough import valid_resume_quote
from api.domain.rental_progressive import bind_task_control_v2, bind_task_proposal_v2

ORIGINAL = json.loads((Path(__file__).parent / 'fixtures' /
    'original_C41_F2_control_intake_failure.json').read_text())
TURN = ORIGINAL['turns'][1]
QUOTE = TURN['proposals'][0]['proposal']['task_context']['control_quote']


@pytest.mark.parametrize('suffix', ['', '。'])
def test_original_whole_current_search_permission_envelope(suffix):
    quote = QUOTE + suffix
    message = TURN['message'].replace(QUOTE + '；', QUOTE + '。') if suffix else TURN['message']
    # A compound control needs its separately proposed request conjunct;
    # the standalone lexical control helper does not invent that goal.
    raw = TURN['proposals'][0]['proposal']['task_context'] | {'control_quote': quote}
    bound = bind_task_proposal_v2(raw, message=message)
    assert bound.control == 'resume' and bound.control_quote == quote
    assert bound.control_span == (message.index(quote), message.index(quote) + len(quote))


@pytest.mark.parametrize('change', [
    lambda q: '如果可以，' + q,
    lambda q: '假设' + q,
    lambda q: '房东说：' + q,
    lambda q: '朋友说：' + q,
    lambda q: '我以前说过' + q,
    lambda q: '明天' + q,
    lambda q: '“' + q + '”',
    lambda q: '我没有同意' + q,
    lambda q: q + '，这只是一个例子',
    lambda q: q + '，这是我以前说的',
    lambda q: q + '，明天再执行',
    lambda q: q + '，但我不同意搜索',
    lambda q: q + '，但先保持暂停',
    lambda q: q + '？',
    lambda q: q.replace('请实际查询', '不要实际查询'),
    lambda q: q.replace('现在可以', '现在不可以'),
])
def test_qualifier_or_noncurrent_carrier_never_grants_complete_or_clipped_consent(change):
    message = change(QUOTE) + '。'
    assert not valid_resume_quote(message.rstrip('。'), message)
    assert not valid_resume_quote(QUOTE, message)
    for quote in (QUOTE, message.rstrip('。')):
        raw = TURN['proposals'][0]['proposal']['task_context'] | {'control_quote': quote}
        with pytest.raises(ValueError):
            bind_task_control_v2(raw, message=message)


@pytest.mark.parametrize('tail', ['请解释附近房源', '请问附近房源是什么意思',
    '预算2200', '地址需要地点工具核对', '请先问我校区', '请实际查询附近房源然后联系房东'])
def test_unproved_sibling_cannot_be_absorbed_into_search_permission(tail):
    quote = QUOTE.split('，')[0] + '，' + tail
    assert not valid_resume_quote(quote, quote + '。')


def test_no_search_intake_original_is_not_comparison_permission():
    turn = ORIGINAL['turns'][0]
    raw = turn['proposals'][0]['proposal']['task_context']
    # SPEC096 records an affirmative objective even while effects are paused.
    bound = bind_task_proposal_v2(raw, message=turn['message'])
    assert bound.goals[0].kind == 'personal_comparison'
    assert bind_task_control_v2(raw, message=turn['message']) is None

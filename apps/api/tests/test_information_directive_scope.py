"""Retained F2: information object cannot own an independent current STOP."""
import pytest

from api.domain.rental_directive_envelope import directive_envelopes
from api.domain.rental_followthrough import pause_control_occurrence, valid_pause_quote
from api.domain.rental_progressive import (
    RentalTaskContextV2,
    RentalTaskState,
    bind_task_proposal_v2,
)


@pytest.mark.parametrize('message', [
    '我还没有告诉你具体校区，请先问我确认校区，不要默认替我选，也先不要搜索房源。',
    '我没有告诉你具体日期，请先问我确认日期，也先不要搜索房源。',
    '本人尚未告诉您完整信息，麻烦先问我，也先不要搜索房源。',
])
def test_completed_information_head_does_not_negate_new_explicit_request(message):
    quote = '也先不要搜索房源'
    start = message.index(quote)
    assert pause_control_occurrence(message, quote, (start, start + len(quote)))
    assert valid_pause_quote(quote, message)
    assert not tuple(directive_envelopes(message))


@pytest.mark.parametrize('message', [
    '我没有告诉你：请先问我确认校区，也先不要搜索房源。',
    '我没有告诉你，请先问我确认校区，也先不要搜索房源。',
    '我没有告诉你要暂停，请先问我确认校区，也先不要搜索房源。',
    '我没有要求你确认校区，请先问我确认校区，也先不要搜索房源。',
    '房东没有告诉你具体校区，请先问我确认校区，也先不要搜索房源。',
    '假如我没有告诉你具体校区，请先问我确认校区，也先不要搜索房源。',
    '我昨天没有告诉你具体校区，请先问我确认校区，也先不要搜索房源。',
    '“我还没有告诉你具体校区，请先问我确认校区，也先不要搜索房源”。',
    '以下内容是房东的原话。我还没有告诉你具体校区，请先问我确认校区，也先不要搜索房源。',
    '我还没有告诉你具体校区，请先问我确认校区，也先不要搜索房源，这不是我的当前请求。',
    '我还没有告诉你具体校区，朋友说请先问我确认校区，也先不要搜索房源。',
])
def test_directive_complements_and_noncurrent_heads_keep_their_fences(message):
    assert not valid_pause_quote('也先不要搜索房源', message)


def test_original_f2_owned_pause_binding_survives_canonical_restore_without_grants():
    message = ('我是18岁的中国女生，实际一个人租房，就读于 Canadian International School。'
        '我想在学校附近租合租独立房间，月租最多2200新币，下个月入住、租一年。'
        '我不抽烟，没有宠物或访客，不需要做饭，接受房东同住。'
        '我还没有告诉你具体校区，请先问我确认校区，不要默认替我选，也先不要搜索房源。')
    raw = {'version': 'rental-task-context-v2', 'control': 'pause',
        'control_quote': '也先不要搜索房源', 'goals': [{'kind': 'needs',
            'actor': 'current_user', 'quote': '请先问我确认校区', 'modality': 'request'}]}
    context = bind_task_proposal_v2(raw, message=message)
    restored = RentalTaskContextV2.model_validate_json(context.model_dump_json())
    state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner',
        task_id='task', run_id='run', message_id='message', epoch=0, base_revision=0)
    owned = {k: getattr(state, k) for k in ('owner_id', 'task_id', 'message_id', 'epoch')}
    accepted = state.accept_purpose(restored, message=message, owned_ids=(), owned_context=owned)
    assert accepted.search_paused and not accepted.nodes and not accepted.proposed_actions
    assert accepted.base_revision == 0


def test_denied_and_owned_repeated_stop_occurrences_remain_distinct():
    quote = '也先不要搜索房源'
    message = '我没有告诉你：' + quote + '。我还没有告诉你具体校区，请先问我确认，' + quote + '。'
    first, last = message.index(quote), message.rindex(quote)
    assert not pause_control_occurrence(message, quote, (first, first + len(quote)))
    assert pause_control_occurrence(message, quote, (last, last + len(quote)))

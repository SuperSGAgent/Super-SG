"""Retained G5 failure: original same-sentence control, no model/provider calls."""
import pytest

from api.domain.rental_followthrough import valid_resume_quote
from api.domain.rental_progressive import (
    RentalTaskContextV2,
    RentalTaskState,
    bind_task_proposal_v2,
)


@pytest.mark.parametrize('message,quote', [
    ('现在恢复，按1600新币的条件继续找房。', '现在恢复'),
    ('请现在恢复，按照当前的偏好重新搜索房源。', '请现在恢复'),
    ('目前恢复，继续找房。', '目前恢复'),
])
def test_bare_control_requires_adjacent_current_explicit_search_target(message, quote):
    assert valid_resume_quote(quote, message)


@pytest.mark.parametrize('message', [
    '现在恢复。',
    '现在恢复，预算1600。',
    '现在恢复，按1600新币的条件找房。',
    '现在恢复。按1600新币的条件继续找房。',
    '现在恢复，明天继续找房。',
    '现在恢复，下周开始找房。',
    '现在恢复，以后继续找房。',
    '现在恢复，我以前继续找房。',
    '以后，现在恢复，按1600新币的条件继续找房。',
    '以前，现在恢复，按1600新币的条件继续找房。',
    '现在恢复，按1600新币的条件继续找房，这是我以前说过的。',
    '现在恢复，按1600新币的条件继续找房，这只是一个例子。',
    '现在恢复，按1600新币的条件继续找房，但我不允许继续搜索。',
    '现在恢复，按1600新币的条件继续找房，明天再执行。',
    '现在恢复，不要继续找房。',
    '现在恢复，按1600新币的条件继续找房，但先暂停搜索。',
    '如果合适，现在恢复，按1600新币的条件继续找房。',
    '朋友说，现在恢复，按1600新币的条件继续找房。',
    '广告写着：现在恢复，按1600新币的条件继续找房。',
    '以下内容是房东的原话。现在恢复，按1600新币的条件继续找房。',
    '“现在恢复，按1600新币的条件继续找房”。',
    '现在恢复，按1600新币的条件继续找房？',
    '我不是要求现在恢复，按1600新币的条件继续找房。',
    '现在恢复，按1600新币的条件继续找房，这不是我的当前请求。',
    '现在恢复，按1600新币的条件继续找房，这是朋友说的。',
    '现在恢复，预算1600。现在恢复，按1600新币的条件继续找房。',
    '“现在恢复”。现在恢复，按1600新币的条件继续找房。',
    '我昨天说现在恢复，按1600新币的条件继续找房。',
    '现在恢复，先问我预算，再继续找房。',
])
def test_no_cross_occurrence_or_nonactual_target_can_authorize_resume(message):
    assert not valid_resume_quote('现在恢复', message)


def test_serving_binding_and_canonical_restore_accept_same_original_proof():
    message = '现在恢复，按1600新币的条件继续找房。'
    raw = {'version': 'rental-task-context-v2', 'control': 'resume',
        'control_quote': '现在恢复', 'goals': [{'kind': 'personal_comparison',
            'actor': 'current_user', 'quote': '按1600新币的条件继续找房',
            'modality': 'request'}]}
    context = bind_task_proposal_v2(raw, message=message)
    restored = RentalTaskContextV2.model_validate_json(context.model_dump_json())
    state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner',
        task_id='task', run_id='run', message_id='message', epoch=0,
        base_revision=4, search_paused=True)
    owned = {k: getattr(state, k) for k in ('owner_id', 'task_id', 'message_id', 'epoch')}
    accepted = state.accept_purpose(restored, message=message, owned_ids=(), owned_context=owned)
    assert not accepted.search_paused
    assert accepted.purpose.control_span == (0, len('现在恢复'))
    assert not accepted.nodes and not accepted.proposed_actions
    assert accepted.base_revision == 4  # No preference update or implicit work.


@pytest.mark.parametrize('quote', [
    '这次恢复',
    '这次恢复，按照1800新币的条件继续搜索房源',
    '这次恢复，按照1800新币的条件继续搜索房源。',
])
def test_original_f3_full_envelope_and_predicate_share_one_occurrence_proof(quote):
    message = '这次恢复，按照1800新币的条件继续搜索房源。'
    raw = {'version': 'rental-task-context-v2', 'control': 'resume',
        'control_quote': quote, 'goals': [{'kind': 'personal_comparison',
            'actor': 'current_user', 'quote': '按照1800新币的条件继续搜索房源',
            'modality': 'request'}]}
    assert valid_resume_quote(quote, message)
    context = bind_task_proposal_v2(raw, message=message)
    restored = RentalTaskContextV2.model_validate_json(context.model_dump_json())
    state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner',
        task_id='task', run_id='run', message_id='message', epoch=0,
        base_revision=4, search_paused=True)
    owned = {k: getattr(state, k) for k in ('owner_id', 'task_id', 'message_id', 'epoch')}
    accepted = state.accept_purpose(restored, message=message, owned_ids=(), owned_context=owned)
    assert not accepted.search_paused and not accepted.nodes
    assert accepted.purpose.control_quote == quote


@pytest.mark.parametrize('message', [
    '房东说，这次恢复，按照1800新币的条件继续搜索房源。',
    '如果可以，这次恢复，按照1800新币的条件继续搜索房源。',
    '这次恢复，按照1800新币的条件继续搜索房源，但是先保持暂停。',
    '这次恢复，按照1800新币的条件继续搜索房源，这只是一个例子。',
    '以下内容是房东的原话。这次恢复，按照1800新币的条件继续搜索房源。',
    '“这次恢复，按照1800新币的条件继续搜索房源。”',
])
def test_full_envelope_does_not_bypass_original_owner_or_competing_scope(message):
    assert not valid_resume_quote('这次恢复，按照1800新币的条件继续搜索房源。', message)

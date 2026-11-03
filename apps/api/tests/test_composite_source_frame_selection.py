"""An original source frame constrains every question shape, not model IDs."""
import pytest
from test_original_source_selector_frame import case
from test_task_purpose_v2_binding import proposal

from api.domain.rental_progressive import bind_task_proposal_v2
from api.services.rental_task_lifecycle import (
    canonical_source_scope,
    reconcile_goal_scope,
)

QUESTION = '广告有没有明确写最多住几个人？'
PREFIX = '只看你刚才列出的第一条广告：'


def bound_case(question=QUESTION, *, picked=0, prefix=PREFIX):
    tools, ids, _ = case()
    tools.message = prefix + question
    purpose = bind_task_proposal_v2(proposal(question, 'source_inspection',
        listing_ids=[str(ids[picked])], original_text=True), message=tools.message)
    return tools, ids, purpose


def test_original_non_anaphoric_question_keeps_first_not_all_three_disclosed_sources():
    tools, ids, purpose = bound_case()
    before = purpose.model_dump()
    accepted, scope = reconcile_goal_scope(tools, purpose)
    assert accepted.goals[0].listing_ids == (str(ids[0]),)
    assert scope == {str(ids[0])} == canonical_source_scope(tools, accepted)
    assert purpose.model_dump() == before
    assert tools.task_state.search_paused and not tools.task_state.nodes


@pytest.mark.parametrize('picked', [1, 2])
def test_frame_does_not_repair_wrong_nonempty_owned_ids(picked):
    tools, _, purpose = bound_case(picked=picked)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, purpose)
    assert not tools.task_state.nodes


@pytest.mark.parametrize('question', [
    '第二条广告有没有明确写最多住几个人？',
    'Second House 广告有没有明确写最多住几个人？',
    'First House 和 Second House 广告有没有明确写最多住几个人？',
    '未推荐的广告有没有明确写最多住几个人？',
    '没有提到的广告有没有明确写最多住几个人？',
])
def test_explicit_question_scope_cannot_be_overridden_by_first_frame(question):
    tools, _, purpose = bound_case(question)
    with pytest.raises(ValueError):
        reconcile_goal_scope(tools, purpose)
    assert not tools.task_state.nodes


@pytest.mark.parametrize('question', [
    '第一条广告有没有明确写最多住几个人？',
    'First House 广告有没有明确写最多住几个人？',
])
def test_matching_explicit_question_selector_still_uses_canonical_scope(question):
    tools, ids, purpose = bound_case(question)
    accepted, scope = reconcile_goal_scope(tools, purpose)
    assert scope == {str(ids[0])} and accepted.goals[0].listing_ids == (str(ids[0]),)


@pytest.mark.parametrize('prefix', [
    '房东说只看你刚才列出的第一条广告：',
    '假如只看你刚才列出的第一条广告：',
    '不要只看你刚才列出的第一条广告：',
])
def test_noncurrent_frames_do_not_grant_source_access(prefix):
    with pytest.raises(ValueError):
        tools, _, purpose = bound_case(prefix=prefix)
        reconcile_goal_scope(tools, purpose)


@pytest.mark.parametrize('prefix', ['第一条太贵。', '不要看第一条广告。'])
@pytest.mark.parametrize('question', [
    '请核对第二条广告有没有明确写最多住几个人？',
    '请核对Second House 广告有没有明确写最多住几个人？',
])
def test_completed_other_source_statement_does_not_pollute_independent_request(prefix, question):
    tools, ids, purpose = bound_case(question, prefix=prefix, picked=1)
    before = purpose.model_dump()
    accepted, scope = reconcile_goal_scope(tools, purpose)
    assert scope == {str(ids[1])} == canonical_source_scope(tools, accepted)
    assert accepted.goals[0].listing_ids == (str(ids[1]),)
    assert purpose.model_dump() == before
    assert tools.task_state.search_paused and not tools.task_state.nodes


@pytest.mark.parametrize('prefix', ['第一条太贵。', '不要看第一条广告。'])
def test_completed_other_source_statement_cannot_donate_ambiguous_source_scope(prefix):
    tools, _, purpose = bound_case(prefix=prefix)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, purpose)
    assert not tools.task_state.nodes


@pytest.mark.parametrize('prefix', ['假如只看第一条广告：', '不要只看第一条广告：'])
def test_same_sentence_noncurrent_frame_is_not_escaped_by_explicit_question(prefix):
    with pytest.raises(ValueError):
        tools, _, purpose = bound_case(
            '请核对第二条广告有没有明确写最多住几个人？', prefix=prefix, picked=1)
        reconcile_goal_scope(tools, purpose)


PLURAL_QUESTION = '请核对First House 和 Second House 广告有没有明确写最多住几个人？'


@pytest.mark.parametrize('prefix', ['', '第三条太贵。', '不要看第三条广告。'])
def test_independent_explicit_plural_scope_survives_completed_other_source_sentence(prefix):
    tools, ids, purpose = bound_case(PLURAL_QUESTION, prefix=prefix)
    goal = purpose.goals[0].model_copy(update={'listing_ids': tuple(map(str, ids[:2]))})
    purpose = purpose.model_copy(update={'goals': (goal,)})
    before = purpose.model_dump()
    accepted, scope = reconcile_goal_scope(tools, purpose)
    assert scope == set(map(str, ids[:2])) == canonical_source_scope(tools, accepted)
    assert accepted.goals[0].listing_ids == tuple(map(str, ids[:2]))
    assert purpose.model_dump() == before
    assert tools.task_state.search_paused and not tools.task_state.nodes


@pytest.mark.parametrize('prefix', ['', '第三条太贵。', PREFIX])
def test_plural_question_cannot_admit_extraneous_id_or_escape_first_only_frame(prefix):
    tools, ids, purpose = bound_case(PLURAL_QUESTION, prefix=prefix)
    picked = ids[:2] if prefix == PREFIX else (ids[0], ids[2])
    purpose = purpose.model_copy(update={'goals': (
        purpose.goals[0].model_copy(update={'listing_ids': tuple(map(str, picked))}),)})
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, purpose)
    assert not tools.task_state.nodes

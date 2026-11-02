"""Full original FIRST-only restriction survives a price-question quote shape."""
from uuid import uuid4

import pytest
from test_rental_task_lifecycle_v2 import tools_for
from test_task_purpose_v2_binding import proposal

from api.domain.rental_progressive import bind_task_proposal_v2
from api.services.rental_task_lifecycle import (
    canonical_source_scope,
    reconcile_goal_scope,
)

QUOTE = '它的报价到底是整间房给两个人住的月租，还是单人价或床位价？'
MESSAGE = '现在先只看你上一条实际展示的第一套广告，其他房子先不讨论，也不要重新搜索。' + QUOTE + '广告没有说清楚的就直接告诉我没说清楚；不要把还没确定的夫妻入住条件说成已经接受。'


def case(message=MESSAGE, picked=0):
    tools = tools_for()
    tools.message = message
    tools.task_state = tools.task_state.model_copy(update={'purpose': None, 'search_paused': True})
    ids = (uuid4(), uuid4(), uuid4())
    tools.historical_listing_ids = set(ids)
    tools.source_consultation_refs = tuple({'listing_id': str(key), 'title': title,
        'previously_selected': 'true' if i < 2 else 'false',
        'display_sequence': '1', 'latest_turn_sequence': '1',
        'presentation_role': 'selected' if i < 2 else 'disclosed',
        'displayed_name': '' if i < 2 else title,
        'authority': 'historical_reference_not_current_fact'}
        for i, (key, title) in enumerate(zip(ids, ('First House', 'Second House', 'Pending House'), strict=True)))
    purpose = bind_task_proposal_v2(proposal(QUOTE, 'source_inspection',
        listing_ids=[str(ids[picked])], original_text=True), message=message)
    return tools, ids, purpose


def test_original_clipped_question_resolves_first_not_all_selected_and_pending_sources():
    tools, ids, purpose = case()
    original = purpose.model_dump(mode='json')
    accepted, allowed = reconcile_goal_scope(tools, purpose)
    assert accepted.goals[0].listing_ids == (str(ids[0]),)
    assert allowed == {str(ids[0])}
    assert canonical_source_scope(tools, accepted) == allowed
    assert accepted.goals[0].quote == QUOTE and accepted.goals[0].span == purpose.goals[0].span
    assert purpose.model_dump(mode='json') == original
    assert tools.task_state.search_paused and not tools.task_state.nodes


@pytest.mark.parametrize('prefix', [
    '“请只看上一条第一套广告”是旧例句。',
    '房东说只看上一条第一套广告。',
    '不要只看上一条第一套广告。',
    '以后只看上一条第一套广告。',
    '稍后只看上一条第一套广告。',
    '以前我说只看上一条第一套广告。',
    '请只看上一条第一套广告，也只看上一条第二套广告。',
    '请只看上一条第一套广告。顺便讨论一下通勤。',
    '',
])
def test_anaphor_does_not_borrow_unknown_noncurrent_or_conflicting_selector(prefix):
    tools, _, purpose = case(prefix + QUOTE)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, purpose)
    assert not tools.task_state.nodes


@pytest.mark.parametrize('picked', [1, 2])
def test_wrong_nonempty_owned_id_does_not_become_authority(picked):
    tools, _, purpose = case(picked=picked)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, purpose)


def test_standalone_unique_owned_source_question_preserves_existing_canonical_referent():
    tools, ids, _ = case()
    tools.message = '它的押金该怎么核对？'
    tools.historical_listing_ids = {ids[0]}
    tools.source_consultation_refs = tools.source_consultation_refs[:1]
    bound = bind_task_proposal_v2(proposal(tools.message, 'source_inspection',
        listing_ids=[str(ids[0])], original_text=True), message=tools.message)
    accepted, allowed = reconcile_goal_scope(tools, bound)
    assert allowed == {str(ids[0])} and accepted.goals[0].listing_ids == (str(ids[0]),)


def test_explicit_current_selector_in_anaphoric_quote_needs_no_prior_sentence():
    tools, ids, _ = case()
    tools.message = '这套广告（上一条第一套）的报价该怎么理解？'
    bound = bind_task_proposal_v2(proposal(tools.message, 'source_inspection',
        listing_ids=[str(ids[0])], original_text=True), message=tools.message)
    accepted, allowed = reconcile_goal_scope(tools, bound)
    assert allowed == {str(ids[0])} and accepted.goals[0].listing_ids == (str(ids[0]),)


def test_explicit_other_ordinal_in_question_cannot_be_overridden_by_earlier_frame():
    tools, ids, _ = case()
    quote = '这套广告上一条第二套的价格有哪些依据？'
    tools.message = '请只看上一条第一套广告。' + quote
    bound = bind_task_proposal_v2(proposal(quote, 'source_inspection',
        listing_ids=[str(ids[0])], original_text=True), message=tools.message)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, bound)

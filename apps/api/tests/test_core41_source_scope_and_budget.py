"""CORE40 original failures are development cases, not new blind outcomes."""
from uuid import uuid4

import pytest
from test_core38_answer_price_scope import factual_tools
from test_rental_task_lifecycle_v2 import tools_for
from test_task_purpose_v2_binding import proposal

from api.domain.conversation_agent import AgentStep
from api.domain.rental_price_evidence import monthly_claims
from api.domain.rental_progressive import bind_task_proposal_v2
from api.services.rental_price_validation import validate_advertised_monthly_prices
from api.services.rental_task_lifecycle import (
    canonical_source_scope,
    reconcile_goal_scope,
)


@pytest.mark.parametrize('reply', [
    '如果只是讨论每月700新元的预算，一般会在位置、房间大小和隐私之间取舍。',
    '假如有人只有每月700的预算，可以考虑较远地区，但没有保证有供应。',
    '你每月1000新元的预算保持不变。',
    '如果只有700新元/月的预算，应核对每月总支出。',
])
def test_budget_noun_after_monthly_amount_is_not_an_advertised_price(reply):
    validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply), factual_tools())
    assert monthly_claims(reply)  # Raw source/strict default was not weakened.


@pytest.mark.parametrize('reply', [
    '这间房每月700新元的预算就够。',
    '广告每月700新元的预算。',
    '这间房，按每月700新元的预算就可以租。',
    '例如月租700新元的预算房间。',
    '每月700新元的预算，就是这间房的报价。',
])
def test_budget_postfix_does_not_hide_an_actual_offer_antecedent(reply):
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply), factual_tools())


def test_named_offer_after_budget_postfix_remains_an_advertised_price_claim():
    from test_rental_price_validation import fixture

    tools, _ = fixture()
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_advertised_monthly_prices(AgentStep(action='answer',
            reply='每月700新元的预算，Braddell View就能租到。'), tools)


def source_case(message='继续把刚才广告的原来源和计价方式说清楚吧。', *, picked='second', kind='source_inspection'):
    tools = tools_for()
    tools.message = message
    tools.task_state = tools.task_state.model_copy(update={'purpose': None, 'search_paused': True})
    ids = (uuid4(), uuid4())
    tools.historical_listing_ids = set(ids)
    tools.source_consultation_refs = tuple({'listing_id': str(key), 'title': title,
        'display_sequence': 2, 'latest_turn_sequence': 2, 'source_run_id': 'owned-disclosed-run'}
        for key, title in zip(ids, ('Alpha House', 'Beta House'), strict=True))
    values = {'first': (str(ids[0]),), 'second': (str(ids[1]),), 'empty': (),
        'foreign': (str(uuid4()),), 'extra': (str(ids[1]), str(uuid4()))}
    raw = proposal(message.rstrip('。'), kind, listing_ids=values[picked],
        **({'original_text': True} if kind == 'source_inspection' else {}))
    return tools, ids, bind_task_proposal_v2(raw, message=message)


def test_actual_owned_subset_is_completed_from_current_literal_user_selector_only():
    tools, ids, bound = source_case()
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        canonical_source_scope(tools, bound)  # Public strict scope remains strict.
    before = tools.state.model_dump()
    accepted, allowed = reconcile_goal_scope(tools, bound)
    assert accepted.goals[0].listing_ids == tuple(map(str, ids))
    assert allowed == set(map(str, ids))
    assert accepted.goals[0].quote == bound.goals[0].quote
    assert accepted.goals[0].span == bound.goals[0].span
    assert accepted.goals[0].original_text
    assert tools.state.model_dump() == before and tools.task_state.search_paused
    assert not tools.task_state.unresolved_goal_obligations
    assert canonical_source_scope(tools, accepted) == allowed


@pytest.mark.parametrize('picked', ['empty', 'foreign', 'extra'])
def test_empty_foreign_or_extraneous_ids_remain_non_authorizing(picked):
    tools, _, bound = source_case(picked=picked)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, bound)
    assert tools.task_state.search_paused and not tools.task_state.nodes
    assert tools.task_state.unresolved_goal_obligations[0].goal == bound.goals[0]


def test_explicit_single_ordinal_is_not_expanded_to_another_disclosed_source():
    tools, ids, bound = source_case('只核对刚才第二条广告原文。')
    accepted, allowed = reconcile_goal_scope(tools, bound)
    assert accepted.goals[0].listing_ids == (str(ids[1]),)
    assert allowed == {str(ids[1])}
    wrong, _, bad = source_case('只核对刚才第二条广告原文。', picked='first')
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(wrong, bad)


@pytest.mark.parametrize('case', ['hidden', 'ambiguous', 'latest_empty', 'undisclosed', 'legacy'])
def test_incomplete_selector_or_other_protocol_is_never_widened(case):
    message = {'hidden': '核对没有提到的广告原文。', 'ambiguous': '核对可能推荐过的广告原文。',
        'latest_empty': '核对上一轮广告原文。'}.get(case, '核对刚才广告原文。')
    tools, _, bound = source_case(message)
    if case == 'latest_empty':
        tools.source_consultation_refs = tuple(dict(ref, latest_turn_sequence=3) for ref in tools.source_consultation_refs)
    elif case == 'undisclosed':
        tools.source_consultation_refs = ()
    elif case == 'legacy':
        tools.task_protocol = 'rental-task-context-v1'
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, bound)
    assert tools.task_state.search_paused and not tools.task_state.nodes


def test_comparison_semantics_do_not_gain_a_subset_completion_exception():
    tools, _, bound = source_case(kind='owned_comparison')
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, bound)

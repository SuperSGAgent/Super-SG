"""Relative presentation predicates compose before temporal source selection."""
import pytest
from test_rental_source_collections import collection_fixture

from api.domain.rental_source_references import source_set_scope
from api.services.rental_source_consultation import consultation_calls, consultation_ids


@pytest.mark.parametrize('message', [
    '把前一条里仅作线索、没列为合适推荐的广告原文给我核对一下。',
    '只核对上一条未列入合适推荐的广告原文。',
    '只看上一条没有作为合适选项推荐给我的广告原文。',
    '把上一条没被列为适合推荐的那两条原文给我。',
    '核对前一个回复里没有认定为合适推荐的来源原文。',
    'Read the ads not listed as suitable recommendations in the previous reply.',
    'Read the listings you did not recommend in your last answer.',
])
def test_relative_nonrecommendation_is_the_exact_latest_disclosed_set(message):
    tools, ids = collection_fixture(message)
    scope = source_set_scope(message)
    assert scope.latest and scope.role == 'disclosed' and not scope.ambiguous
    assert consultation_ids(tools) == ids[1:3]
    calls = consultation_calls(tools, tools_remaining=4, seconds_remaining=30, search_paused=True)
    assert tuple(call.listing_id for call in calls) == ids[1:3]
    assert all(call.tool == 'listings.detail' for call in calls)


@pytest.mark.parametrize('message', [
    '只看前一条列为合适推荐的广告原文。',
    '上一条已向我推荐的原文给我。',
    'Read the ads recommended in the last answer.',
])
def test_positive_presentation_role_never_includes_pending_sources(message):
    tools, ids = collection_fixture(message)
    assert consultation_ids(tools) == (ids[0],)


@pytest.mark.parametrize('message', [
    '把上一条可能没列为合适推荐的原文给我。',
    '把上一条没列为合适推荐和列为合适推荐的广告原文都核对。',
    '只看上一条并非没推荐的广告原文。',
    '只看上一条没被证明不合适但你未必推荐的房源原文。',
    'Read ads you might not have recommended in the previous reply.',
    '把上一条没有提及的广告原文给我。',
    '我说的是前一条没有作为推荐的，不是未展示的广告原文。',
])
def test_unknown_hidden_or_contradictory_predicate_does_not_widen_scope(message):
    tools, _ = collection_fixture(message)
    assert not consultation_ids(tools)
    assert not consultation_calls(tools, tools_remaining=4, seconds_remaining=30, search_paused=True)


@pytest.mark.parametrize('mode', ['control_only', 'no_disclosed', 'unknown_role', 'reset'])
def test_relative_role_has_no_old_selected_or_hidden_fallback(mode):
    tools, _ = collection_fixture('只核对前一条没列为合适推荐的广告原文。')
    if mode == 'control_only':
        tools.source_consultation_refs = tuple({**r, 'latest_turn_sequence': '8'} for r in tools.source_consultation_refs)
    elif mode == 'no_disclosed':
        tools.source_consultation_refs = tuple(r for r in tools.source_consultation_refs if r['presentation_role'] != 'disclosed')
    elif mode == 'unknown_role':
        tools.source_consultation_refs = tuple({**r, 'presentation_role': 'unknown'} for r in tools.source_consultation_refs)
    else:
        tools.context_reset = True
    if mode != 'reset':
        assert not consultation_ids(tools)
    assert not consultation_calls(tools, tools_remaining=4, seconds_remaining=30, search_paused=True)


def test_deictic_and_literal_previous_reply_remain_different():
    assert not source_set_scope('只看刚才展示过的第一套原文。').latest
    assert source_set_scope('只看前一条回复的第一套广告原文。').latest

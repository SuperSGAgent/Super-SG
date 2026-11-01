"""Generic displayed-source deixis is not a literal latest-answer anchor."""
from uuid import uuid4

import pytest
from test_rental_source_collections import collection_fixture
from test_rental_source_consultation import source_fixture

from api.domain.conversation_agent import ConversationContext, ReadHome, SearchHomes
from api.domain.preferences import PreferenceState
from api.services.conversation_tools import ConversationTools
from api.services.rental_source_consultation import consultation_ids


def test_trusted_legacy_server_context_still_allows_only_owned_old_source():
    old, hidden = uuid4(), uuid4()
    context = ConversationContext(preferences=PreferenceState(), search_paused=True,
        historical_candidate_refs=({'listing_id': str(old)},))
    tools = ConversationTools(context, message='只核对刚才广告原文，不要新搜索', message_id='source')
    assert tools.paused_source_read_allowed(ReadHome(tool='listings.detail', listing_id=old))
    assert not tools.paused_source_read_allowed(ReadHome(tool='listings.detail', listing_id=hidden))
    assert not tools.paused_source_read_allowed(SearchHomes(tool='listings.search'))


@pytest.mark.parametrize('message', [
    '暂停，只核对刚才实际展示过的第一套广告原文里的价格和入住限制，不查新房或路线。',
    '暂停，不查新房或路线，只核对刚才展示过的第一套广告原文。',
])
def test_generic_deictic_source_ordinal_keeps_trusted_baseline_order(message):
    tools, rows = source_fixture()
    tools.message = message
    assert consultation_ids(tools) == (rows[0].listing_id,)


@pytest.mark.parametrize('message', [
    '只核对上一条未推荐的广告原文。',
    'Show the ads not recommended in your last answer.',
    '只核对刚才的回答里未推荐的广告原文。',
])
def test_literal_latest_nonrecommended_never_falls_back_to_legacy_selected(message):
    tools, _ = source_fixture()
    tools.message = message
    assert not consultation_ids(tools)


def test_generic_source_history_survives_control_only_latest_but_literal_scope_does_not():
    tools, _ = collection_fixture('只核对刚才广告原文，不查新房或路线。')
    tools.source_consultation_refs = tuple({**ref, 'latest_turn_sequence': '8'} for ref in tools.source_consultation_refs)
    assert consultation_ids(tools)  # Actual owned history, not a hidden frontier.
    tools.message = '只核对上一条未推荐的广告原文。'
    assert not consultation_ids(tools)
    tools.message = '只核对上一条推荐的广告原文。'
    assert not consultation_ids(tools)


def test_new_temporal_role_frames_still_filter_before_ordinal():
    tools, ids = collection_fixture('只核对上一条未推荐的第一条广告原文。')
    assert consultation_ids(tools) == (ids[1],)
    tools.message = '只核对上一条推荐的广告原文。'
    assert consultation_ids(tools) == (ids[0],)

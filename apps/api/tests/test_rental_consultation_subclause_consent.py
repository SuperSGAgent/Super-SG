"""Independent request gold: read displayed source, without fresh discovery.

Positive source consent and negative search consent are different operations;
no request here authorizes new listings, routes or hidden source IDs.
"""
import pytest
from test_rental_source_consultation import source_fixture

from api.domain.conversation_agent import ReadHome
from api.domain.rental_followthrough import source_consultation_requested
from api.services.rental_source_consultation import consultation_calls, consultation_ids


@pytest.mark.parametrize('message', [
    '暂停，只核对刚才实际展示过的第一套广告原文里的价格和入住限制，不查新房或路线。',
    '暂停，不查新房或路线，只核对刚才展示过的第一套广告原文。',
    '暂停，只核对第一套广告原文，不要查看其他新房。',
    '暂停，不再查新房，只核对第一套广告原文里的报价。',
    '暂停，只读取第一套原文，不需要核对新房。',
    '暂停，只核对第一套广告原文，别看其他房源。',
])
def test_positive_owned_source_read_survives_negative_discovery_subclause(message):
    tools, rows = source_fixture()
    tools.message = message
    assert source_consultation_requested(message)
    assert consultation_ids(tools) == (rows[0].listing_id,)
    calls = consultation_calls(tools, tools_remaining=3, seconds_remaining=30,
                               search_paused=True)
    assert len(calls) == 1 and isinstance(calls[0], ReadHome)
    assert calls[0].listing_id == rows[0].listing_id
    assert not consultation_calls(tools, attempted_ids=(rows[0].listing_id,),
        tools_remaining=3, seconds_remaining=30, search_paused=True)


@pytest.mark.parametrize('message', [
    '暂停，不要核对第一套广告原文，也不要查新房或路线。',
    '暂停，不查新房，也不核对第一套广告原文。',
    '暂停，不需要读取第一套原文。',
    '暂停，只保存预算，不要核对第一套原文。',
    '假设暂停，只核对第一套广告原文，不查新房或路线。',
    '如果只核对第一套广告原文，不查新房，会怎样？',
    '有人说“只核对第一套广告原文，不查新房”，这是什么意思？',
    '“只核对第一套广告原文”这句话是什么意思？不查新房。',
])
def test_negated_hypothetical_or_quoted_source_operation_never_authorizes_read(message):
    tools, _ = source_fixture()
    tools.message = message
    assert not source_consultation_requested(message)
    assert not consultation_calls(tools, tools_remaining=3, seconds_remaining=30,
                                  search_paused=True)


def test_positive_source_request_does_not_authorize_an_unshown_ordinal():
    tools, _ = source_fixture()
    tools.message = '暂停，只核对第四套原文，不查新房或路线。'
    assert source_consultation_requested(tools.message)
    assert not consultation_ids(tools)
    assert not consultation_calls(tools, tools_remaining=3, seconds_remaining=30,
                                  search_paused=True)

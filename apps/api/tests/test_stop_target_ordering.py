"""Execution-target order does not change restrictive control authority."""

import pytest

from api.domain.rental_followthrough import (
    pause_control_occurrence,
    rental_search_control,
    valid_pause_quote,
)


@pytest.mark.parametrize('quote', [
    '先暂停广告搜索和路线计算',
    '停止房源搜索以及通勤规划',
    '暂停搜索广告和计算路线',
    '广告搜索和路线计算先停止',
    '先不要广告搜索或计算路线',
    '暂时停止新房源搜索和新路线计算',
])
def test_composed_execution_targets_share_exact_owned_stop_proof(quote):
    prefix = '按刚才的预算保留条件，'
    quote = '但' + quote
    message = prefix + quote + '。'
    assert rental_search_control(message) == 'pause'
    assert valid_pause_quote(quote, message)
    assert pause_control_occurrence(message, quote, (len(prefix), len(prefix) + len(quote)))
    # Target ordering cannot weaken the existing complete-clause proof.
    assert not valid_pause_quote(quote[1:], message)


@pytest.mark.parametrize('message', [
    '不要暂停广告搜索和路线计算。',
    '广告写着“暂停广告搜索和路线计算”。',
    '如果需要，暂停广告搜索和路线计算。',
    '朋友说：暂停广告搜索和路线计算。',
    '是否要暂停广告搜索和路线计算？',
    '暂停广告发布。',
    '暂停租金计算。',
    '暂停广告搜索和转账付款。',
    '暂停广告搜索后恢复路线计算。',
])
def test_target_ordering_does_not_create_ownership_or_expand_scope(message):
    assert rental_search_control(message) is None
    quote = '暂停广告搜索和路线计算'
    assert not valid_pause_quote(quote, message)


def test_stop_remains_restrictive_when_a_later_clause_proposes_resume():
    assert rental_search_control('先暂停广告搜索。然后继续找房。') == 'pause'

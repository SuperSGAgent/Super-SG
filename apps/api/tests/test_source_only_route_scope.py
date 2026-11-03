"""A current source-only travel prohibition is not global persistent STOP."""
import pytest


@pytest.mark.parametrize('message,expected', [
    ('请只查看已有房源广告来源，不推荐给我，也不要测路线。', None),
    ('请只读广告原文，不用计算通勤路线。', None),
    ('请只查看已有房源广告来源，暂停路线。', None),
    ('请只查看已有房源广告来源，不要搜索或测路线。', None),
    ('请只查看已有房源广告来源。请暂停搜索和路线。', 'pause'),
    ('广告写“只查看房源来源”。不要测路线。', None),
    ('如果只查看房源来源，不要测路线。', None),
    ('不要测路线。', None),
])
def test_source_only_route_restriction_not_global_pause(message, expected):
    from api.domain.rental_followthrough import rental_search_control
    assert rental_search_control(message) == expected

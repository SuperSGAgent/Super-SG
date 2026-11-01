"""Preauthored source-bound material condition cases; ranking is not extended."""
import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.domain.rental_room_facets import room_comparison_facets
from api.services.rental_advice_comparison import comparison_text

GOLD = json.loads((Path(__file__).parent/'fixtures/material_room_condition_gold.json').read_text())


def row(source):
    return SimpleNamespace(title=source.get('title', ''), description=source['description'],
        observation_id=uuid4(), advisor_evidence=None, private_bathroom=None)


def ledger(source, **kwargs):
    source = {'description': source} if isinstance(source, str) else source
    return {f.feature: f for f in room_comparison_facets(row(source), **kwargs)}


@pytest.mark.parametrize('case', GOLD['cases'], ids=lambda case: case['id'])
def test_preimplementation_material_gold_comparison(case):
    rows = [row(source) for source in case['sources']]
    ledgers = [{f.feature: f for f in room_comparison_facets(r,
        offer_room='small' if case['id'] == 'M05' and index == 0 else None)} for index, r in enumerate(rows)]
    expected = {
        'M01': ['present', 'absent'], 'M02': ['present', 'unknown'], 'M03': ['unknown', 'present'],
        'M04': ['absent', 'present'], 'M05': ['unknown', 'unknown'], 'M06': ['present', 'absent'],
        'M07': ['present', 'absent', 'unknown'], 'M08': ['present', 'absent'],
        'M09': ['present', 'absent'], 'M10': ['present', 'absent'], 'M11': ['present', 'absent'],
        'M12': ['present', 'absent'],
    }[case['id']]
    assert [facts['air_conditioning'].status for facts in ledgers] == expected
    for source, facts in zip(rows, ledgers, strict=True):
        for facet in facts.values():
            for proof in facet.evidence:
                assert getattr(source, proof.field)[proof.span[0]:proof.span[1]] == proof.quote
                assert proof.observation_id == str(source.observation_id)
    reply = comparison_text([(r, None, 'source', None, None) for r in rows])
    assert '空调' in reply and '目前没有足够可比较的房间品质依据' not in reply
    if case['id'] == 'M04':
        assert '目前房间无冷气' in reply and '以后可商量安装' in reply
    if case['id'] == 'M06':
        # One usage condition is delivered once, while both original source
        # occurrences remain in the complete evidence ledger.
        assert '8小时' in reply and '8hrs' not in reply and '24小时' not in reply
        original = [p.quote for f in ledgers[0].values() for p in f.evidence]
        assert any('8小时' in q for q in original) and any('8hrs' in q for q in original)
    if case['id'] == 'M08':
        assert ledgers[0]['private_bathroom'].status == 'unknown'
        assert ledgers[1]['private_bathroom'].value is True
    if case['id'] == 'M09':
        assert ledgers[0]['room_area_sqm'].status == 'unknown'
        assert ledgers[1]['room_area_sqm'].value == Decimal('15.79351680')
        assert '不代表房间面积' in reply


@pytest.mark.parametrize('description', [
    '普通房1人1200/月，2人1500/月，房间有空调。',
    '5房式组屋，出租普通房，一个人850/月，有空调。',
    '5-room HDB flat. Common room with aircon. 1 pax1200/month;2pax1500/month.',
])
def test_party_variants_and_flat_layout_not_multiple_offered_rooms(description):
    assert ledger(description)['air_conditioning'].status == 'present'


@pytest.mark.parametrize('description', [
    '普通房有空调，主人房无冷气。', '客厅有空调，出租房间有风扇。',
    '房间以后可安装空调。', '房间空调情况未写。', '房间不是没有冷气。',
])
def test_unbound_other_space_future_or_uncertain_not_present(description):
    assert ledger(description)['air_conditioning'].status == 'unknown'


def test_conflicting_body_and_title_both_retained_not_silently_negative():
    facts = ledger({'title': '普通房有空调', 'description': '房间没有冷气。'})
    ac = facts['air_conditioning']
    assert ac.status == 'conflict' and ac.value is None
    assert {proof.field for proof in ac.evidence} == {'title', 'description'}


def test_selected_offer_scope_not_other_room_and_ranking_unchanged():
    source = '小房间600/月，有窗户风扇；普通房间900/月有空调。'
    facts = ledger(source, offer_room='small')
    assert facts['air_conditioning'].status == 'unknown'
    assert facts['window'].value is True and facts['fan'].value is True
    from test_budget_room_quality import room

    from api.domain.room_quality import comfort_key, value_key
    first, second = room(1200, '普通房有窗'), room(1200, '普通房有窗，有空调')
    assert comfort_key(first) == comfort_key(second)
    assert value_key(first) == value_key(second)


def test_mixed_aircon_usage_and_advertised_transport_not_quoted_as_route_evidence():
    rows = [row({'description': '房间有冷气晚上8小时步行5分钟到MRT。'}),
        row({'description': '没有冷气。'})]
    ac = next(f for f in room_comparison_facets(rows[0]) if f.feature == 'air_conditioning')
    assert ac.status == 'present' and ac.evidence[0].quote == '房间有冷气晚上8小时'
    assert rows[0].description[slice(*ac.evidence[0].span)] == ac.evidence[0].quote
    reply = comparison_text([(r, None, 'source', None, None) for r in rows])
    assert '8小时' in reply and '5分钟' not in reply and 'MRT' not in reply


@pytest.mark.parametrize('description, feature', [
    ('房间有空调但又写没有冷气。', 'air_conditioning'),
    ('房间有窗但又写无窗。', 'window'),
    ('房间private bathroom but shared bathroom.', 'private_bathroom'),
])
def test_same_clause_contradictory_facility_claims_remain_conflict(description, feature):
    assert ledger(description)[feature].status == 'conflict'


def test_current_absence_and_future_installation_in_same_clause_not_current_presence():
    ac = ledger('目前没有冷气但以后可安装空调。')['air_conditioning']
    assert ac.status == 'absent' and ac.limitations

"""Bounded regression for preimplementation independent v6 bed8 gold.

Gold SHA256: 69aabd1762645a9be823fcc2a2a0894ff8516b0671d399f17a78bafe4c81fe55.
Only explicit source-local bed categories, never room size or occupant facts.
"""
from types import SimpleNamespace

import pytest

from api.domain.rental_room_facets import room_comparison_facets
from api.services.rental_advice_comparison import comparison_text


def source(title='', description=''):
    return SimpleNamespace(title=title, description=description, observation_id='bed-source',
        advisor_evidence=None, private_bathroom=None)


def facets(row, offer_room=None):
    return {f.feature: f for f in room_comparison_facets(row, offer_room=offer_room)}


@pytest.mark.parametrize('case,title,description,room,status,value', [
    ('B01', '普通房 Queen 大床', 'Queen bed, fan, aircon晚上只开8小时。', None, 'present', 'Queen bed'),
    ('B02', 'QUEEN BED', 'queen大床，Queen-sized bed。', None, 'present', 'Queen bed'),
    ('B03', '房间 Queen bed', '同一间卧室配 King bed。', None, 'conflict', None),
    ('B04', '房间 Queen bed', '同一间卧室配 single bed。', None, 'conflict', None),
    ('B05', '', '1 pax Single Occupancy，单人入住，限一位租客。', None, 'unknown', None),
    ('B06', '', '小房间单人床，普通房Queen bed。', 'small', 'present', 'single bed'),
    ('B07', '', '客厅有Queen bed，出租卧室以后可加King床。', None, 'unknown', None),
    ('B08', '', '房间有大床，独立一间浴室和一间厕所，位于厨房。', None, 'unknown', None),
])
def test_independent_frozen_bed8(case, title, description, room, status, value):
    row = source(title, description)
    ledger = facets(row, room)
    bed = ledger['bed_size']
    assert (bed.status, bed.value) == (status, value), case
    assert ledger['room_area_sqm'].status == 'unknown'
    for proof in bed.evidence:
        assert getattr(row, proof.field)[slice(*proof.span)] == proof.quote
        assert proof.observation_id == 'bed-source'
        assert proof.scope == 'selected_room'
    if case in {'B01', 'B02', 'B03', 'B04'}:
        assert {proof.field for proof in bed.evidence} == {'title', 'description'}
    if case == 'B01':
        assert '8小时' in ledger['air_conditioning'].evidence[0].quote
    if case == 'B06':
        assert facets(row)['bed_size'].status == 'unknown'
        assert all('Queen' not in proof.quote for proof in bed.evidence)
    if case == 'B08':
        assert ledger['private_bathroom'].status == 'unknown'


@pytest.mark.parametrize('description,value', [
    ('QUEEN-size bed，Queen大床，queenbed', 'Queen bed'),
    ('King-sized bed，KING床，king size bed', 'King bed'),
    ('单人床，SINGLE BED，single-bed', 'single bed'),
])
def test_all_same_clause_aliases_preserve_one_category(description, value):
    bed = facets(source(description=description))['bed_size']
    assert (bed.status, bed.value) == ('present', value)
    assert tuple(proof.quote for proof in bed.evidence) == tuple(description.split('，'))


@pytest.mark.parametrize('description', ['Queen bed and King bed', '单人床以及Queen大床'])
def test_distinct_beds_in_same_clause_remain_conflicting(description):
    assert facets(source(description=description))['bed_size'].status == 'conflict'


@pytest.mark.parametrize('description', [
    'Single Room', 'SingleRoom', 'Single Occupancy', 'SingleOccupancy',
    'room for a single person', '大床', 'double bed', 'superking bed', 'queendom bed',
])
def test_no_category_from_room_occupancy_or_unspecified_bed(description):
    assert facets(source(description=description))['bed_size'].status == 'unknown'


def test_renderer_category_does_not_create_conflict_area_or_ranking_facts():
    row = source('普通房 Queen大床', 'Queen bed，房间有空调晚上只开8小时。')
    other = source(description='房间有单人床。')
    entries = [(r, None, 'source', None, None) for r in (row, other)]
    for chinese in (True, False):
        reply = comparison_text(entries, chinese=chinese)
        assert 'Queen bed' in reply and 'single bed' in reply
        assert '互相矛盾' not in reply and 'conflicting source' not in reply
        assert ('不代表房间面积' if chinese else 'does not establish room area') in reply
        assert '8小时' in reply
    from api.domain.room_quality import room_quality
    assert room_quality(row).features == room_quality(source()).features

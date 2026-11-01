"""Residential query composition preserves evidence and exact catalog identity."""
import pytest

from api.domain.location_catalog import (
    registered_area,
    residential_alternatives,
    station_reference,
)
from api.domain.preferences import PreferenceState, PreferenceValue
from api.services.rental_search import search_request_for_preferences
from api.services.search import resolve_search_locations


@pytest.mark.parametrize(('raw', 'expected'), [
    ('裕廊东或武吉巴督附近', ('裕廊东', '武吉巴督')),
    ('金文泰附近', ('金文泰',)),
    ('金文泰、女皇镇一带', ('金文泰', '女皇镇')),
    ('Jurong East or Bukit Batok nearby', ('Jurong East', 'Bukit Batok')),
    ('裕廊东', ('裕廊东',)),
    ('金文泰/女皇镇', ('金文泰', '女皇镇')),
])
def test_registered_residential_scope_composes_without_rewriting_needs(raw, expected):
    assert residential_alternatives(raw) == expected
    for strength in ('hard', 'soft'):
        state = PreferenceState(values=(PreferenceValue(field='location.area', value=raw,
            strength=strength, source_message_id='m', evidence_text=raw),))
        request = search_request_for_preferences(state, infer_legacy_evidence=False)
        assert (request.locations if strength == 'hard' else request.soft_locations) == expected
        assert state.values[0].value == state.values[0].evidence_text == raw


@pytest.mark.parametrize('raw', [
    '18 Penhas Road, Singapore 208182', '金文泰、未知街道',
    '10 Clementi Road and 20 College Road', '裕廊东附近商场',
    '不是裕廊东或武吉巴督', '武吉巴督附近123号', 'near unknown building',
    'Queen Street', '裕廊东或者', '或者武吉巴督',
])
def test_unknown_or_compound_scopes_are_never_partially_adopted(raw):
    assert residential_alternatives(raw) == (raw,)


def test_exact_residential_identity_beats_overlapping_search_hints():
    result = resolve_search_locations(('裕廊东', '武吉巴督'))
    assert result.status == 'resolved'
    assert result.canonical_areas == ('jurong_east', 'bukit_batok')
    assert result.search_terms


def test_residential_qualifiers_do_not_create_station_defaults():
    assert registered_area('武吉巴督附近') is None
    assert station_reference('武吉巴督附近') is None
    assert station_reference('武吉巴督') is not None

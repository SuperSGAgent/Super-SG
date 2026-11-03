"""Unexamined reference points stay visible beside valid route measurements."""
from copy import deepcopy

import pytest
from test_rental_advice_delivery import fixture

from api.commute.answer_validation import validate_travel_answer
from api.services.rental_advice_delivery import source_bound_advice
from api.services.rental_evidence_preview import observed_preview


@pytest.mark.parametrize('english', [False, True])
@pytest.mark.parametrize('renderer', [source_bound_advice, observed_preview])
def test_source_bound_route_discloses_unexamined_alternates_without_changing_measurement(english, renderer):
    tools, row, _ = fixture()
    tools.message = 'Please compare these rooms and reference travel.' if english else '比较房间和参考行程。'
    tools.observations['route']['other_origin_references_not_compared'] = ['Caldecott MRT', 'Toa Payoh MRT']
    before = deepcopy(tools.observations)
    answer = renderer(tools, listing_ids=(row.listing_id,))
    assert answer is not None
    assert ('remain unexamined' if english else '参考点尚未逐一比较') in answer.reply
    assert 'Braddell MRT' in answer.reply
    assert ('not establish the fastest origin' if english else '不能认定最快起点') in answer.reply
    validate_travel_answer(answer, tools, identity=tools.search_identity)
    for ref in answer.travel_references:
        assert answer.reply[ref.reply_start:ref.reply_end] == ref.text
        assert ref.minutes == 30
    assert tools.observations == before


def test_no_incomplete_reference_claim_for_an_observation_with_no_unexamined_points():
    tools, row, _ = fixture()
    for other in (None, []):
        if other is not None:
            tools.observations['route']['other_origin_references_not_compared'] = other
        answer = source_bound_advice(tools, listing_ids=(row.listing_id,))
        assert answer is not None and '参考点尚未逐一比较' not in answer.reply


@pytest.mark.parametrize('bad_binding', ['task_id', 'observation_id', 'catalog_revision'])
def test_stale_or_foreign_route_does_not_gain_a_disclosure_or_measurement(bad_binding):
    tools, row, _ = fixture()
    tools.observations['route']['other_origin_references_not_compared'] = ['Caldecott MRT']
    tools.observations['route']['binding'][bad_binding] = 'foreign'
    assert observed_preview(tools, listing_ids=(row.listing_id,)) is None


def test_already_conveyed_route_gains_missing_scope_once_without_rewriting_claim():
    from test_rental_commute_delivery import active_pool, answer

    from api.services.rental_commute_delivery import deliver_reference_commutes

    tools, rows = active_pool()
    original = deliver_reference_commutes(answer(rows), tools)
    tools.observations['source-1']['other_origin_references_not_compared'] = ['Pioneer MRT']
    disclosed = deliver_reference_commutes(original, tools)
    assert disclosed.reply.startswith(original.reply)
    assert disclosed.reply.count('参考点尚未逐一比较') == 1
    assert disclosed.travel_references == original.travel_references
    validate_travel_answer(disclosed, tools, identity=tools.search_identity)
    assert deliver_reference_commutes(disclosed, tools) == disclosed

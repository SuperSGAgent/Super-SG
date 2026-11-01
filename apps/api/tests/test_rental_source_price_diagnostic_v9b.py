"""Source quote provenance is not an applicable party-specific rent."""
from copy import deepcopy

import pytest
from test_rental_source_facet_completeness_v9b import GOLD, with_source

from api.services.conversation_agent import bind_execution_evidence, validate_answer
from api.services.rental_advice_delivery import source_advice_projection
from api.services.rental_source_facet_delivery import source_facet_delivery_complete
from api.services.rental_source_quotation import source_quotation_occurrences


def test_original_frozen_sf16_all_source_price_and_ac_conditions_survive():
    case = next(case for case in GOLD if case['id'] == 'SF16')
    tools, selected, other = with_source(case)
    before = deepcopy((tools.state, tools.observations))
    answer = bind_execution_evidence(source_advice_projection(tools, listing_ids=(selected.listing_id,)).answer, tools)
    validate_answer(answer, tools)
    for expected in case['expected']['deliver_exact_source_spans']:
        assert expected['quote'] in answer.reply
        assert any(item.listing_id == str(other.listing_id) and item.observation_id == str(other.observation_id)
            and item.field == expected['field'] and item.source_start == expected['span'][0]
            and item.source_end == expected['span'][1] and item.text == expected['quote']
            for item in source_quotation_occurrences(answer, tools))
    assert source_facet_delivery_complete(answer, tools)
    assert answer.listing_ids == (selected.listing_id,)
    assert '不是当前人数适用的完整月租' in answer.reply
    assert (tools.state, tools.observations) == before


@pytest.mark.parametrize('raw,expected', [
    ('两个人住1200一个月，单人价格请询问。空调每晚8小时，on timer，超额$5/hour。', '两个人住1200一个月，单人价格请询问。'),
    ('两个人住1800一个月，单人价格请询问。空调每晚8小时，on timer，超额$5/hour。', '两个人住1800一个月，单人价格请询问。'),
    ('2 pax $1350/month, single occupancy price on enquiry.\nAircon 8 hours on timer, extra $5/hour.', '2 pax $1350/month, single occupancy price on enquiry.'),
])
def test_source_price_context_keeps_party_month_and_inquiry_not_applicable_price(raw, expected):
    from test_source_purpose_claim_boundary_v8 import advert

    from api.domain.rental_price_evidence import compatible_monthly_price_proofs
    from api.services.rental_source_price_delivery import (
        source_price_diagnostic_line,
        source_price_diagnostic_units,
    )
    case = next(case for case in GOLD if case['id'] == 'SF16')
    tools, _, original = with_source(case)
    row = original.model_copy(update={'description': raw, 'advisor_evidence': advert(raw).advisor_evidence})
    units = source_price_diagnostic_units(row, tools.decision(original))
    assert any(expected in unit.quote for unit in units)
    assert not compatible_monthly_price_proofs(row, occupants=1)
    for unit in units:
        assert getattr(row, unit.field)[slice(*unit.span)] == unit.quote
    text = source_price_diagnostic_line('已读来源', units)
    assert expected in text and '不是当前人数适用的完整月租' in text
    assert '5/hour' not in text  # a different sentence's equipment fee is not monthly-price context


def test_no_incompatible_price_issue_does_not_copy_source_quote():
    from api.services.rental_source_price_delivery import source_price_diagnostic_units
    case = next(case for case in GOLD if case['id'] == 'SF16')
    tools, _, row = with_source(case)
    decision = tools.decision(row).model_copy(update={'price_issues': ()})
    assert not source_price_diagnostic_units(row, decision)


@pytest.mark.parametrize('removed', ['两个人住1200一个月，单人价格请询问。', '单人价格请询问', '不是当前人数适用的完整月租'])
def test_final_completeness_rejects_inquiry_price_or_unknown_omission_even_with_new_valid_quote_proof(removed):
    from dataclasses import replace

    from api.services.rental_source_facet_delivery import issue_source_facet_delivery
    from api.services.rental_source_quotation import _payload, issue_source_quotations
    case = next(case for case in GOLD if case['id'] == 'SF16')
    tools, selected, _ = with_source(case)
    original = source_advice_projection(tools, listing_ids=(selected.listing_id,)).answer
    manifest = tools._source_facet_delivery_manifests[_payload(original)]
    point = original.reply.index(removed)
    changed = original.model_copy(update={'reply': original.reply[:point] + original.reply[point + len(removed):]})
    # Fresh server-like quote issuance for surviving exact pieces must not
    # substitute for complete material provenance in the existing manifest.
    valid = []
    for item in source_quotation_occurrences(original, tools):
        if item.reply_start >= point + len(removed):
            valid.append(replace(item, reply_start=item.reply_start-len(removed), reply_end=item.reply_end-len(removed)))
        elif item.reply_end <= point:
            valid.append(item)
    issue_source_quotations(changed, tools, valid)
    issue_source_facet_delivery(changed, tools, manifest.drafts, scope_ids=manifest.scope_ids)
    assert not source_facet_delivery_complete(changed, tools)


def test_shared_projector_is_used_by_owned_scope_without_new_source_or_admission():
    from test_rental_owned_comparison import factual_tools

    from api.services.rental_owned_comparison import owned_source_comparison
    tools, rows = factual_tools()
    case = next(case for case in GOLD if case['id'] == 'SF16')
    from test_source_purpose_claim_boundary_v8 import advert
    row = rows[-1].model_copy(update={'description': case['source']['description'],
        'advisor_evidence': advert(case['source']['description'], tags=('可煮',)).advisor_evidence})
    tools.search_result = tools.search_result.model_copy(update={'listings': (*rows[:-1], row)})
    # Owned requests retain their existing explicitly read source scope only.
    tools.message = '比较刚才的两套，不找新房，不重新算通勤。请说明空调使用时段、定时器和冷气费。'
    before = deepcopy((tools.state, tools.observations))
    answer = owned_source_comparison(tools)
    assert answer is not None
    assert '两个人住1200一个月，单人价格请询问。' in answer.reply
    assert answer.listing_ids == ()
    assert (tools.state, tools.observations) == before


def test_price_proof_occurrences_cannot_be_replaced_with_only_ac_occurrences():
    from api.services.rental_source_quotation import issue_source_quotations
    case = next(case for case in GOLD if case['id'] == 'SF16')
    tools, selected, other = with_source(case)
    answer = source_advice_projection(tools, listing_ids=(selected.listing_id,)).answer
    occurrences = source_quotation_occurrences(answer, tools)
    assert source_facet_delivery_complete(answer, tools)
    issue_source_quotations(answer, tools, [item for item in occurrences
        if item.listing_id != str(other.listing_id) or item.source_start != 0])
    assert not source_facet_delivery_complete(answer, tools)


def test_source_price_sentence_cannot_borrow_another_room_or_equipment_sentence():
    from api.services.rental_source_price_delivery import source_price_diagnostic_units
    case = next(case for case in GOLD if case['id'] == 'SF16')
    tools, _, row = with_source(case)
    raw = '2 pax $1350/month, single price on enquiry. Master room $2400/month. Fan 24 hours.'
    row = row.model_copy(update={'description': raw})
    units = source_price_diagnostic_units(row, tools.decision(row))
    assert any(unit.quote == '2 pax $1350/month, single price on enquiry.' for unit in units)
    assert all('Fan' not in unit.quote and not ('1350' in unit.quote and '2400' in unit.quote) for unit in units)

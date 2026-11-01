"""Exact quotation authority is distinct from assistant suitability claims."""
from types import SimpleNamespace

import pytest
from test_rental_source_consultation import add_read, source_fixture

from api.services.rental_progressive_gate import (
    _validate_named_sources,
    validate_personalized_selection,
)
from api.services.rental_source_consultation import (
    original_quotation_spans,
    source_consultation_quote,
)


def quote_fixture():
    tools, rows = source_fixture()
    tools.message = '保持暂停，只核对刚才第一套广告原文，不查新房或路线。'
    # A distinct nonselected current advertisement shares the owned source's
    # title; matching its words is not evidence that it was recommended.
    rows[1].title = rows[0].title
    rows[1].address = rows[0].address
    tools.decision = lambda row: SimpleNamespace(eligibility='excluded', conditions=())
    add_read(tools, rows[0])
    return tools, rows, source_consultation_quote(tools)


def test_owned_original_title_not_assistant_claim_about_same_name_other_source():
    tools, rows, answer = quote_fixture()
    assert answer is not None and answer.listing_ids == (rows[0].listing_id,)
    spans = original_quotation_spans(answer, tools)
    assert spans and any(rows[0].title in text for _, _, text in spans)
    _validate_named_sources(answer, tools)


@pytest.mark.parametrize('change', ['append', 'mutate', 'foreign_quote'])
def test_changed_or_foreign_original_payload_has_no_quote_authority(change):
    tools, rows, answer = quote_fixture()
    if change == 'append':
        answer = answer.model_copy(update={'reply': answer.reply+'\nGamma House适合你入住。'})
    elif change == 'mutate':
        answer = answer.model_copy(update={'reply': answer.reply.replace('小房600', '小房500')})
    else:
        answer = answer.model_copy(update={'listing_ids': (rows[1].listing_id,)})
    assert not original_quotation_spans(answer, tools)
    with pytest.raises(ValueError, match='PERSONAL_ELIGIBILITY'):
        validate_personalized_selection(answer, tools)

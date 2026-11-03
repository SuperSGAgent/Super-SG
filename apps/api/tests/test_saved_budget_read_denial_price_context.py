"""Original C22 factual answer must not be replaced by a price fallback."""
import json
from pathlib import Path

import pytest
from test_core38_answer_price_scope import factual_tools
from test_core42_saved_budget_acknowledgement import with_budget

from api.domain.conversation_agent import AgentStep
from api.domain.rental_price_evidence import monthly_claims
from api.services.rental_price_validation import validate_advertised_monthly_prices


def test_original_hypothetical_answer_preserves_saved_budget_without_offer_claim():
    original = json.loads((Path(__file__).parent / 'fixtures/original_hypothetical_budget_reply.json').read_text())
    tools = with_budget(factual_tools(), original['accepted_budget'])
    before = tools.state.model_dump()
    reply = original['proposal']['reply']
    assert [claim.amount for claim in monthly_claims(reply)] == [2100]
    validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply), tools)
    assert tools.state.model_dump() == before


@pytest.mark.parametrize('denial', [
    '这次不重新查广告', '本轮不会搜索房源', '我不再读取广告',
])
def test_closed_discovery_denial_does_not_make_budget_restatement_an_offer(denial):
    reply = f'预算仍保留为两人合计每月 S$2,100，{denial}。'
    validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply),
        with_budget(factual_tools(), 2100))
    assert [claim.amount for claim in monthly_claims(reply)] == [2100]


@pytest.mark.parametrize('reply', [
    '预算仍保留为两人合计每月 S$2,100，这次不重新查广告，这间房已确认。',
    '预算仍保留为两人合计每月 S$2,100，这次不重新查广告但已找到房源。',
    '预算仍保留为两人合计每月 S$2,100，这次不重新查广告的房间已确认。',
    '预算仍保留为两人合计每月 S$2,100，这次不重新查广告，是主人房的租金。',
    '预算仍保留为两人合计每月 S$2,100，这次不重新查广告，地址已确认。',
    '预算仍保留为两人合计每月 S$2,100，广告说这次不重新查广告。',
    '预算仍保留为两人合计每月 S$2,400，这次不重新查广告。',
    '预算仍保留为两人合计每月 S$2,100，这次不重新查广告；普通房月租2200。',
    '预算仍保留为两人合计每月 S$2,100，这次不重新查Bugis广告。',
    '预算仍保留为两人合计每月 S$2,100，这次不重新查广告里的价格。',
    '这套普通房的预算仍保留为两人合计每月 S$2,100，这次不重新查广告。',
])
def test_no_discovery_words_do_not_waive_actual_or_different_price(reply):
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply),
            with_budget(factual_tools(), 2100))


def test_no_saved_budget_does_not_acquire_number_from_discussion():
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_advertised_monthly_prices(AgentStep(action='answer',
            reply='预算仍保留为两人合计每月 S$2,100，这次不重新查广告。'), factual_tools())


def test_named_source_check_keeps_original_sentence_and_claim_offsets():
    text = '预算仍保留为两人合计每月 S$2,100，这次不重新查广告。'
    claims = monthly_claims(text, answer_cost_basis=True, accepted_budget=2100,
        source_names=('广告',))
    assert len(claims) == 1
    assert text[claims[0].start:claims[0].end] == '每月 S$2,100'
    assert text[claims[0].number_start:claims[0].number_end] == '2,100'

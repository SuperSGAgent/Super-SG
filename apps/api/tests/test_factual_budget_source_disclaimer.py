"""A denied source label is not a positive listing-price antecedent."""
import json
from pathlib import Path

import pytest
from test_core38_answer_price_scope import factual_tools
from test_core42_saved_budget_acknowledgement import with_budget
from test_rental_price_validation import fixture

from api.domain.conversation_agent import AgentStep
from api.domain.rental_price_evidence import monthly_claims
from api.services.rental_price_validation import validate_advertised_monthly_prices


def original():
    return json.loads((Path(__file__).parent / 'fixtures' /
        'original_C30_factual_budget_delivery_failure.json').read_text())


@pytest.mark.parametrize('index', [0, 1])
def test_original_accepted_factual_drafts_deliver_saved_budget_not_offer(index):
    value = original()
    tools = with_budget(factual_tools(), value['accepted_budget'])
    reply = value['proposals'][index]['reply']
    before = tools.state.model_dump()
    validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply), tools)
    assert tools.state.model_dump() == before
    assert monthly_claims(reply)  # Raw source producer still sees the numbers.


@pytest.mark.parametrize('reply', [
    '3000只是一个假设上限，不是广告报价；目前两人合计每月2700新币的预算不变。',
    '预算仍是两人合计每月2700新币，也不会为此搜索新广告。',
    '目前两人合计每月2700新币的预算不变，不为这个假设搜索新广告。',
    '预算仍是两人合计每月2700新币，也不重新查广告。',
])
def test_closed_source_disclaimers_do_not_prevent_saved_budget_acknowledgement(reply):
    validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply),
        with_budget(factual_tools(), 2700))


@pytest.mark.parametrize('reply', [
    '不是广告报价；这间房每月2700新币。',
    '不是广告报价；目前每月2700新币的预算不变，这间房已确认可租。',
    '不是广告报价；目前每月2700新币的预算不变，Braddell View就能租到。',
    '目前每月2700新币的预算不变，也不会为此搜索新广告但这间房已确认。',
    '目前每月2600新币的预算不变，也不会为此搜索新广告。',
    '不是广告报价；预算与条件不变，普通房每月2700新币。',
])
def test_disclaimers_never_hide_actual_offer_wrong_budget_or_unknown_tail(reply):
    tools = with_budget(factual_tools(), 2700)
    source_tools, _ = fixture()
    tools.search_result = source_tools.search_result
    tools.search_identity = source_tools.search_identity
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply), tools)

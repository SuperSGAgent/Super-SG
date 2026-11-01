"""Saved requirements are not offer evidence; CORE41 failure is not blind data."""
import pytest
from test_core38_answer_price_scope import factual_tools
from test_rental_price_validation import fixture

from api.domain.conversation_agent import AgentStep
from api.domain.preferences import PreferenceField, PreferenceValue
from api.domain.rental_price_evidence import monthly_claims
from api.services.rental_price_validation import validate_advertised_monthly_prices


def with_budget(tools, amount=900):
    tools.state = tools.state.model_copy(update={'values': (PreferenceValue(
        field=PreferenceField.BUDGET_MAX_MONTHLY_SGD, value=amount, strength='hard',
        source_message_id='accepted-user-message', evidence_text='房租连水电每月900以内'),)})
    return tools


@pytest.mark.parametrize('reply', [
    '预算和地区维持每月900新元以内、北部或东北部。',
    '你的预算与入住人数不变，预算及区域要求继续按每月900新元以内处理。',
    '预算与之前确认的生活条件一起保留，每月900新元以内。',
    '预算、人数都保留；预算及其他条件仍按900新元/月以内。',
    'Your budget and area preferences remain at monthly rent SGD900.',
])
def test_saved_budget_is_a_requirement_not_a_monthly_offer(reply):
    tools = with_budget(factual_tools(('needs',)))
    before = tools.state.model_dump()
    validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply), tools)
    assert tools.state.model_dump() == before
    assert monthly_claims(reply)  # default raw-source semantics unchanged


@pytest.mark.parametrize('reply', [
    '预算可以找到含水电每月900新币。',
    '预算和地区不变，这间房每月900新元。',
    '预算和地区保持每月900新元，这就是这间房的报价。',
    '预算和地区维持每月900新元，Braddell View就能租到。',
    '广告预算和地区维持每月900新元。',
    '预算和地区每月900新元就有房。',
    '预算和地区维持每月900新元，可租房间已确认。',
    'Your budget and area match monthly rent SGD900, this room is available.',
    '预算和地区维持每月800新元。',
    '预算和地区维持每月900新元，是主人房的租金。',
    '预算900，独立房每月900新元。',
    '预算和地区不变，普通房月租900新元。',
    '预算900，床位每月900新元。',
    'Your budget remains unchanged, bedroom monthly rent SGD900.',
])
def test_saved_budget_cannot_authorize_an_actual_or_different_price(reply):
    tools, _ = fixture()
    with_budget(tools)
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply), tools)


def test_without_saved_budget_mixed_field_prose_does_not_bypass_validation():
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_advertised_monthly_prices(AgentStep(action='answer',
            reply='预算和地区维持每月900新元。'), factual_tools(('needs',)))

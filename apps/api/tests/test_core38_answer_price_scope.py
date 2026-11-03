"""CORE37 first failures become development checks, not fresh acceptance."""
from uuid import uuid4

import pytest
from test_rental_price_validation import fixture

from api.domain.conversation_agent import AgentStep, ConversationContext
from api.domain.preferences import PreferenceState
from api.domain.rental_price_evidence import monthly_claims
from api.domain.rental_progressive import (
    RentalTaskContextV2,
    RentalTaskGoal,
    RentalTaskState,
)
from api.services.conversation_tools import ConversationTools
from api.services.rental_price_validation import validate_advertised_monthly_prices


def factual_tools(kinds=('factual',)):
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message='广告里押一付一是什么意思？', message_id='current', user_id='owner',
        task_id=uuid4(), task_protocol='rental-task-context-v2')
    tools.task_state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner',
        task_id=str(tools.task_id), run_id=str(uuid4()), message_id='current', epoch=0, base_revision=0,
        search_paused=True, purpose=RentalTaskContextV2(version='rental-task-context-v2', goals=tuple(
            RentalTaskGoal(kind=kind, quote='广告里押一付一是什么意思', span=(0, 13),
                actor='current_user', modality='request') for kind in kinds)))
    return tools


def test_actual_budget_cost_basis_restatement_is_not_a_listing_offer():
    reply = ('明白，改为替弟弟找：马来西亚男生、白班、不抽烟，一人独住一间；'
             '预算仍是含水电每月900新币以内，地区仍为北部或东北部。他预计什么时候入住？')
    validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply), factual_tools(('needs',)))
    # Do not change the raw-source producer's strict default semantics.
    assert [c.amount for c in monthly_claims(reply)] == [900]


def test_actual_deposit_example_is_not_an_available_advertisement():
    reply = ('“押一付一”通常指交一个月租金作押金，再预付一个月租金。'
             '例如月租700新元，起租时这两项合计1400新元；中介费、印花税、水电等若另计，还要另外准备。'
             '押金不是最后一个月的租金，退还时间、扣款条件应以租约为准。\n\n'
             '如果只是讨论700新元预算，一般会在离地铁的距离、房间大小、独住还是床位，以及空调和水电是否另收费之间取舍。'
             '若坚持独立房间，可以先考虑较远或较小的房间；若接受床位，则要权衡隐私和同住安排。'
             '不能只看广告月租，还要看每月总支出及入住首笔费用。\n\n'
             '这只是一般说明，不代表已找到700新元的房源。你的1000新元预算和原有房间条件不变，继续暂停搜索和路线查询。')
    validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply), factual_tools())
    assert [c.amount for c in monthly_claims(reply)] == [700]


@pytest.mark.parametrize('reply,amount', [
    ('比如月租 S$700，签约时这两项合计 S$1,400；印花税、中介费或其他费用另看合同。', 700),
    ('假设月租SGD700，入住时押金与预付租金共SGD1400。', 700),
    ('例如月租$700，起租时两者总计$1,400；其他费用按合同支付。', 700),
    ('比如700新元/月，签约时这两项合计1400新元。', 700),
    ('例如月租1000新元，这两项合计通常是2000新元；其他费用另算。', 1000),
    ('假设月租900新元，押金和首月预付租金加起来一般需要1800新元；中介费是否另收应核对合同。', 900),
    ('比如月租 SGD700，入住前这两项总共通常要付 SGD1,400；印花税、中介费或其他费用另看合同。', 700),
])
def test_general_currency_and_arithmetic_surface_forms_keep_example_scope(reply, amount):
    validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply), factual_tools())
    assert [c.amount for c in monthly_claims(reply)] == [amount]


@pytest.mark.parametrize('reply', [
    '预算含水电，但这间房每月900新币。',
    '广告预算仍是含水电每月900新币。',
    '预算可以找到含水电每月900新币。',
    '例如Braddell View月租700新元。',
    '例如月租700新元，这间房符合你。',
    '例如月租700新元，房源可以推荐。',
    '例如月租700新元，普通房出租。',
    '例如月租700，是已确认的独立房间报价。',
    '例如月租700，地址在宏茂桥。',
    '这间房已经确认，例如月租700新元，起租时这两项合计1400新元。',
    '这间房已经确认，比如月租 S$700，签约时这两项合计 S$1,400；印花税另看合同。',
    '比如月租 S$700，签约时这两项合计 S$1,300；其他费用另看合同。',
    '例如月租1000新元，这间房押金与预付合计通常是2000新元；其他费用另算。',
    '例如月租1000新元，这两项合计通常是2000新元；宏茂桥普通房。',
    '例如月租1000新元，这两项合计通常是1900新元；其他费用另算。',
    '例如月租1000新元，网络费合计2000新元；其他费用另算。',
    '例如月租1000新元，这两项合计并非2000新元；其他费用另算。',
    '例如月租1000新元，这两项合计至少2000新元；其他费用另算。',
    '例如月租700新元，起租时这两项合计1400新元；Jurong普通房。',
    '例如月租700新元，起租时这两项合计1300新元。',
    '例如月租700新元。这里还有月租800新元。',
])
def test_factual_label_does_not_waive_actual_or_unbounded_offer_claims(reply):
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply), factual_tools())


@pytest.mark.parametrize('kinds', [(), ('needs',), ('factual', 'source_browse'), ('factual', 'personal_comparison')])
def test_nonfactual_or_mixed_turn_cannot_waive_a_price(kinds):
    tools = factual_tools(kinds)
    tools.task_state = tools.task_state.model_copy(update={'search_paused': False})
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_advertised_monthly_prices(AgentStep(action='answer', reply='例如月租700新元，起租时这两项合计1400新元。'), tools)


@pytest.mark.parametrize('selection', ['listing_ids', 'citations', 'legacy', 'boolean', 'unknown_protocol'])
def test_selection_citation_or_legacy_label_is_not_general_consultation(selection):
    tools = factual_tools()
    kwargs = {'listing_ids': (uuid4(),)} if selection == 'listing_ids' else {'citations': ('ads',)} if selection == 'citations' else {}
    if selection == 'legacy':
        tools.task_protocol = False
    elif selection == 'boolean':
        tools.task_protocol = True
    elif selection == 'unknown_protocol':
        tools.task_protocol = 'future-unknown'
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_advertised_monthly_prices(AgentStep(action='answer', reply='例如月租700新元，起租时这两项合计1400新元。', **kwargs), tools)


def test_known_source_name_after_example_cannot_hide_the_specific_offer():
    source_tools, _ = fixture()
    tools = factual_tools()
    tools.search_result = source_tools.search_result
    tools.search_identity = source_tools.search_identity
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_advertised_monthly_prices(AgentStep(action='answer', reply='例如月租700新元，起租时这两项合计1400新元；Braddell View。'), tools)

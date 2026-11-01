"""Current cited-listing/room monthly assertions, not arbitrary number matching."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.domain.conversation_agent import AgentStep
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState
from api.services.conversation_agent import bind_execution_evidence, validate_answer


def fixture(descriptions=None):
    descriptions = descriptions or [('Braddell View', '小房间：$980/月，普通房1180，不包水电网。')]
    rows = [SimpleNamespace(listing_id=uuid4(), observation_id=uuid4(), title=name,
        address=name, description=text, advisor_group='pending', hard_failure_reasons=())
        for name, text in descriptions]
    state = PreferenceState()
    tools = SimpleNamespace(state=state, original=state, message='先浏览现有广告',
        search_result=SimpleNamespace(listings=rows), search_identity=state_identity(state),
        observed_listing_ids={r.listing_id for r in rows}, sources={'ads':{'tool':'listings.search'}},
        source_listing_ids={'ads':{r.listing_id for r in rows}}, observations={}, notes={})
    return tools, rows


def check(reply, tools, rows):
    raw = AgentStep(action='answer', intent='preview', reply=reply,
        listing_ids=tuple(r.listing_id for r in rows), citations=('ads',))
    bound = bind_execution_evidence(raw, tools)
    validate_answer(bound, tools)
    return bound


@pytest.mark.parametrize('reply', [
    'Braddell View：普通房S$1,180/月。',
    'Braddell View：普通房月租1180。',
    'Braddell View：普通房1180 per month.',
    'Braddell View: common room monthly rent $1,180.',
    'Braddell View：小房980/月，普通房1180/月。',
    'Braddell View：普通房980/月。',  # Same amount, wrong room.
])
def test_room_period_cannot_be_borrowed_from_another_offer(reply):
    tools, rows = fixture()
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        check(reply, tools, rows)


@pytest.mark.parametrize('reply', [
    'Braddell View：小房980/月，普通房报价1180，计价周期待确认。',
    'Braddell View：小房广告月租S$980；普通房1180，周期未说明。',
    'Braddell View：记录标价1180，不当作已确认单人月租。',
    'Braddell View：普通房报价S$1,180。',
    '预算每月1491新币，普通房报价1180，周期未说明。',
    '你希望控制预算1491/月；广告仍需核实。',
    '按10月28日08:30出发，租期12或24个月，参考路线稍后核实。',
])
def test_bare_advertised_prices_and_nonprice_goals_do_not_gain_a_monthly_period(reply):
    tools, rows = fixture()
    assert check(reply, tools, rows).reply == reply


def test_unrelated_listing_with_same_monthly_amount_cannot_authorize_named_advertisement():
    tools, rows = fixture([('Braddell View','小房980/月，普通房1180。'),
        ('Other House','普通房1180/月。')])
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        check('Braddell View普通房1180/月。', tools, rows)
    check('Other House普通房1180/月。', tools, rows)


def test_ambiguous_multiple_listing_amount_requires_bounded_review_not_number_search():
    tools, rows = fixture([('Alpha House','普通房1100/月。'),('Beta House','普通房1200/月。')])
    with pytest.raises(ValueError, match='ambiguous listing scope'):
        check('普通房月租1200。', tools, rows)
    check('Alpha House：普通房1100/月。\nBeta House：普通房1200/月。', tools, rows)


def test_unselected_or_uncited_source_with_same_amount_is_not_proof():
    tools, rows = fixture([('Braddell View','普通房报价1180。'),('Other House','普通房1180/月。')])
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        check('Braddell View普通房1180/月。', tools, rows[:1])
    tools.source_listing_ids['ads'] = {rows[0].listing_id}
    with pytest.raises(ValueError):
        check('Other House普通房1180/月。', tools, rows)


def test_browsing_explicit_monthly_quote_does_not_require_party_binding():
    tools, rows = fixture([('Example House','普通房租金$1200/月。')])
    check('Example House普通房月租1200；对应人数待确认。', tools, rows)
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        check('Example House单人普通房月租1200。', tools, rows)


def test_separate_explicit_party_month_variants_keep_exact_party_scope():
    tools, rows = fixture([('Example House','单人1300/月；双人1700/月。')])
    check('Example House单人1300/月，双人1700/月。', tools, rows)
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        check('Example House单人1700/月。', tools, rows)


def test_factual_monthly_offer_survives_unrelated_no_landlord_text():
    tools, rows = fixture([('Example House','普通房$1200/month, no landlord, daily amenities included.')])
    check('Example House普通房月租1200。', tools, rows)


def test_same_amount_elsewhere_in_same_advertisement_does_not_bind_a_bare_room():
    tools, rows = fixture([('Example House','小房1180/月，普通房报价1180。')])
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        check('Example House普通房1180/月。', tools, rows)
    check('Example House小房1180/月，普通房报价1180，周期未确认。', tools, rows)


@pytest.mark.parametrize('change', ['unseen','state','no_citation'])
def test_current_source_and_observation_admission_still_required(change):
    tools, rows = fixture()
    if change == 'unseen': tools.observed_listing_ids.clear()
    elif change == 'state': tools.search_identity = 'old'
    else: tools.source_listing_ids.clear()
    with pytest.raises(ValueError):
        check('Braddell View小房980/月。', tools, rows)


@pytest.mark.parametrize('reply', ['预算内这套普通房1180/月。',
    '预算1500，普通房1180/月。', 'Within budget this common room costs1180/month.'])
def test_budget_word_cannot_hide_an_advertised_monthly_assertion(reply):
    tools, rows = fixture()
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        check(reply, tools, rows)


@pytest.mark.parametrize('party', ['两个人住', '两位女生', '2个人', '两名租客'])
def test_general_party_wording_cannot_launder_a_one_person_monthly_offer(party):
    tools, rows = fixture([('Example House','单人1200/月。')])
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        check(f'Example House{party}1200/月。', tools, rows)


def test_unpunctuated_two_room_source_keeps_only_its_explicit_period():
    tools, rows = fixture([('Braddell View','小房间980/月 普通房1180')])
    check('Braddell View小房980/月，普通房1180，周期未说明。', tools, rows)
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        check('Braddell View普通房1180/月。', tools, rows)


def test_unlabelled_numbered_card_cannot_inherit_previous_listing_source():
    tools, rows = fixture([('Alpha House','普通房1100/月。'),('Beta House','普通房报价1100。')])
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        check('1. Alpha House普通房1100/月。\n2. 普通房1100/月。', tools, rows)
    tools, rows = fixture([('Alpha House','普通房1100/月。'),('Beta House','普通房1200/月。')])
    check('1. Alpha House普通房1100/月。\n2. 普通房1200/月。', tools, rows)


def test_unique_document_room_scope_can_qualify_its_local_monthly_quote():
    tools, rows = fixture([('普通房出租','租金1200/月')])
    check('普通房1200/月。', tools, rows)


def test_same_source_party_header_is_reused_only_with_exact_amount_offer_span():
    tools, rows = fixture([('Laguna Park普通房','适合夫妻，每月1200水电网平摊。不是中介。')])
    check('Laguna Park普通房：夫妻两个人住，每月1200。', tools, rows)


def test_bullet_scoped_single_and_double_monthly_offers_do_not_absorb_fee_ranges():
    tools, rows = fixture([('Kelantan Road普通房','普通房出租 • 1人：$1,200/月 • 2人：$1,500/月 • 电费每月30–50。')])
    check('Kelantan Road普通房：一人1200/月，双人1500/月。', tools, rows)


@pytest.mark.parametrize('reply', ['已记下：最高月租：S$1693 / 月。找房仍暂停。',
    '只作假设：若一人住、总预算仍是每月S$1,687，条件不变。'])
def test_real_receipt_and_hypothetical_budget_restating_are_not_advertisement_claims(reply):
    from api.services.rental_price_validation import monthly_claims
    assert not monthly_claims(reply)


def test_named_ad_highest_monthly_claim_is_not_a_budget_restating_escape():
    tools, rows = fixture()
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        check('Braddell View普通房最高月租1180。', tools, rows)


def test_circled_second_card_cannot_inherit_previous_monthly_price_proof():
    tools, rows = fixture([('Alpha House','普通房1100/月。'),('Beta House','普通房报价1100。')])
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        check('1. Alpha House普通房1100/月。\n②普通房1100/月。', tools, rows)


def test_postfix_party_cannot_launder_a_single_person_quote():
    tools, rows = fixture([('Example House','单人1200/月。')])
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        check('Example House租金1200/月（两个人住）。', tools, rows)


def test_adjacent_explicit_room_monthly_offers_remain_independently_quotable():
    tools, rows = fixture([('Braddell View','小房980/月 普通房1180/月。')])
    check('Braddell View小房980/月，普通房1180/月。', tools, rows)


def test_adjacent_quoted_party_variants_keep_each_quote_not_the_previous_party():
    tools, rows = fixture([('Example House','1人1200/月；2人1500/月。')])
    check('Example House：原文“1人1200/月”“2人1500/月”。', tools, rows)

"""Price/fee questions require a direct same-source answer, not an excerpt."""
from types import SimpleNamespace

import pytest
from test_rental_source_consultation import add_read, source_fixture
from test_task_purpose_v2_binding import proposal

from api.domain.rental_progressive import RentalTaskState, bind_task_proposal_v2
from api.domain.rental_source_questions import (
    requested_source_questions,
    source_question_material,
)
from api.services.rental_source_consultation import (
    source_consultation_quote,
    source_question_delivery_complete,
    validate_consultation_delivery,
)
from api.services.rental_source_question_delivery import source_question_text

PRICE = '它的报价到底是整间房给两个人住的月租，还是单人价或床位价？'
FEES = '哪些是广告原文已经写明的，哪些还需要问屋主？如果出现清洁费、押金或水电费，请区分已写明的金额和通常需要询问的项目'
RAW = '普通房出租。1人：$1200/月。2人：$1500/月。电费另计，电费按实际用量计算。根据过往记录，正常使用约$30–$50/月。'


def fixture(question=PRICE, description=RAW):
    tools, rows = source_fixture()
    row = rows[0]
    row.title, row.description = '普通房出租', description
    row.advisor_evidence = SimpleNamespace(multiple_addresses=False, privacy_conflict=False,
        privacy='private_room', source_tags=())
    tools.message = question
    raw = proposal(question, 'source_inspection', listing_ids=[str(row.listing_id)], original_text=True)
    tools.task_protocol = 'rental-task-context-v2'
    tools.context_reset = False
    state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner',
        task_id=str(tools.task_id), run_id='run', message_id='message', epoch=0,
        base_revision=0, search_paused=True)
    tools.task_state = state.accept_purpose(bind_task_proposal_v2(raw, message=question),
        message=question, owned_ids=(str(row.listing_id),), source_scope_ids=(str(row.listing_id),),
        owned_context={'owner_id':'owner','task_id':str(tools.task_id),'message_id':'message','epoch':0})
    add_read(tools, row)
    return tools, row


def test_canonical_source_read_directly_explains_party_room_price_without_eligibility_claim():
    tools, _ = fixture()
    answer = source_consultation_quote(tools)
    assert '双人档为两人合计' in answer.reply
    assert '不是每人的价格，也不是床位单价' in answer.reply
    assert '不等于屋主已接受夫妻入住' in answer.reply


def test_canonical_source_read_separates_advertised_electricity_and_unknown_fees():
    tools, _ = fixture(FEES)
    answer = source_consultation_quote(tools)
    assert '电费：广告文本已写' in answer.reply and '$30–$50/月' in answer.reply
    assert '押金：本轮读到的广告文本未明确' in answer.reply
    assert '清洁费：本轮读到的广告文本未明确' in answer.reply
    assert '水费：本轮读到的广告文本未明确' in answer.reply
    assert '通常待询问的项目' in answer.reply and '本轮没有联系任何人' in answer.reply


@pytest.mark.parametrize('changed', ['multiple_addresses', 'privacy_conflict'])
def test_multi_scope_never_becomes_a_couple_room_total(changed):
    _, row = fixture()
    setattr(row.advisor_evidence, changed, True)
    material = source_question_material(row, ('price_basis',))[0]
    assert not material.room_scope_resolved
    text, _ = source_question_text(row, 'detail', ('price_basis',), chinese=True, reply_start=0)
    assert '双人档为两人合计' not in text and '未能明确绑定' in text


@pytest.mark.parametrize('raw', [
    '普通房单人1200/月，双人价格另询。',
    '普通房每人800/月，两个人可住。',
    '主人房1200/月，普通房2人1500/月。',
])
def test_missing_party_per_person_and_multiple_rooms_not_combined(raw):
    _, row = fixture(description=raw)
    text, _ = source_question_text(row, 'detail', ('price_basis',), chinese=True, reply_start=5)
    assert '双人档为两人合计' not in text


def test_fee_material_never_computes_deposit_or_relabels_historical_use_as_fixed():
    _, row = fixture(description='普通房出租。押金两个月，租金另询。电费按用量。根据过往记录，正常使用约$30–$50/月。')
    text, quotes = source_question_text(row, 'owned-detail',
        ('deposit', 'electricity', 'cleaning_fee'), chinese=True, reply_start=17)
    assert '押金两个月' in text and '$30–$50/月' in text
    assert '不是固定总价' in text and '这不等于没有此费用或免费' in text
    for q in quotes:
        assert row.description[q.source_start:q.source_end] == q.text
        assert text[q.reply_start-17:q.reply_end-17] == q.text
        assert q.source == 'owned-detail' and q.listing_id == str(row.listing_id)


def test_asked_item_omission_or_unsupported_suffix_is_not_complete_delivery():
    tools, _ = fixture(FEES)
    answer = source_consultation_quote(tools)
    assert source_question_delivery_complete(answer, tools)
    changed = answer.model_copy(update={'reply': answer.reply.replace(
        '押金：本轮读到的广告文本未明确', '费用：本轮读到的广告文本未明确')})
    assert not source_question_delivery_complete(changed, tools)
    with pytest.raises(ValueError):
        validate_consultation_delivery(changed, tools)


def test_complete_source_condition_does_not_get_clipped_to_fit():
    from api.services.rental_advice_delivery import AdvicePresentationLimit
    tools, _ = fixture(FEES, '押金约定' + '甲' * 5000 + '，不退还。')
    with pytest.raises(AdvicePresentationLimit):
        source_consultation_quote(tools)


@pytest.mark.parametrize('raw,tail', [
    ('押金$100。🚫不退还。', '不退还'),
    ('清洁费$50。📌退房另加$20。', '退房另加$20'),
    ('押金约定' + '甲' * 900 + '，不退还。', '不退还'),
])
def test_no_emoji_or_new_unit_cap_discards_fee_tail(raw, tail):
    tools, _ = fixture(FEES, raw)
    answer = source_consultation_quote(tools)
    assert tail in answer.reply and len(answer.reply) < 4000


@pytest.mark.parametrize('raw,tail', [
    ('押金$100。📌 Rental Terms • No refund.', 'No refund'),
    ('清洁费$50。📌 租赁条件 • 退房另加$20。', '退房另加$20'),
])
def test_other_section_refund_or_extra_charge_stays_unassigned_not_omitted(raw, tail):
    tools, row = fixture(FEES, raw)
    materials = source_question_material(row, requested_source_questions(tools.task_state))
    assert any(tail in term.quote for material in materials for term in material.terms)


def test_equal_prices_do_not_drop_different_source_occurrences_or_tail_conditions():
    _, row = fixture(description='普通房2人1500/月，限住一年。普通房2人1500/月，短租另询。')
    text, quotes = source_question_text(row, 'detail', ('price_basis',), chinese=True, reply_start=0)
    prices = [q for q in quotes if q.field == 'description' and q.text == '2人1500/月']
    assert len(prices) == 2 and len({q.source_start for q in prices}) == 2
    assert '限住一年' in text and '短租另询' in text

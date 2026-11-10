"""Purpose selection does not change the complete underlying source ledger."""
from types import SimpleNamespace
from uuid import uuid4

from api.domain.preferences import PreferenceField as F
from api.domain.rental_room_facets import room_comparison_facets
from api.services.candidate_pool import ComparisonDeliveryStatus
from api.services.rental_advice_comparison import comparison_text, presentation_plan


def entry(description, *, excluded=False):
    row = SimpleNamespace(title='', description=description, observation_id=uuid4(),
        advisor_evidence=None, private_bathroom=None)
    decision = SimpleNamespace(eligibility='excluded' if excluded else 'eligible',
        conditions=(), comparable_monthly_total=None, price_status='party_or_period_unknown')
    return row, decision, 'source', None, None


def test_bilingual_duplicate_and_surrounding_ad_fields_are_not_dialogue_evidence_dump():
    first = entry('普通房 Queen 大床，冷气(晚上睡觉开8小时)。'
        '300/month (1 pax Single Occupancy) Female only Availability:Tomorrow '
        'Includes aircon (night time 8hrs on timer) WIFI and Queen bed。风扇。')
    other = entry('普通房没有冷气，有风扇。')
    before = room_comparison_facets(first[0])
    reply = comparison_text([first, other])
    assert '8小时' in reply and '8hrs' not in reply
    assert all(word not in reply for word in ('Female', 'Availability', '300/month', 'WIFI'))
    assert reply.count('Queen bed') == 1
    assert '不代表房间面积' in reply
    assert '风扇' not in reply  # Shared feature is not a decision difference.
    assert room_comparison_facets(first[0]) == before
    quotes = [p.quote for f in before for p in f.evidence]
    assert any('Female' in q for q in quotes) and any('8hrs' in q for q in quotes)
    english = comparison_text([first, other], chinese=False)
    assert '8hrs on timer)' in english and 'Female' not in english


def test_other_equipment_hours_cannot_become_an_aircon_limit():
    reply = comparison_text([entry('普通房有空调，热水器24小时开放。'), entry('普通房无冷气。')])
    assert '空调' in reply and '24小时' not in reply


def test_diagnostic_excluded_source_comfort_is_not_promoted_into_normal_advice():
    entries = [entry('普通房有窗。'), entry('普通房冷气晚上8小时，Queen bed，独立一间浴室在厨房。', excluded=True)]
    reply = comparison_text(entries)
    assert 'Queen' not in reply and '8小时' not in reply
    assert '浴室' not in reply
    factual = comparison_text(entries, purpose='owned')
    assert 'Queen bed' in factual and '8小时' in factual


def test_explicit_bathroom_followup_leads_with_each_source_known_or_unknown():
    state = SimpleNamespace(values=[SimpleNamespace(field=F.PRIVATE_BATHROOM_REQUIRED, value=True)])
    entries = [entry('普通房Queen bed，独立一间浴室和一间厕所在厨房。'),
        entry('普通房没有独卫，房间没有冷气。')]
    reply = comparison_text(entries, state=state, purpose='owned')
    assert reply.index('第1项的独立卫生间证据仍不足') < reply.index('空调')
    assert '第2项广告明确写无独立卫生间' in reply
    assert reply.count('独立一间浴室') == 1
    assert '未证明房内独享' in reply


def test_partial_comparison_is_not_hidden_by_a_single_successful_route():
    status = ComparisonDeliveryStatus(status='partial', reason='measurement_pending', checked_count=2, requested_count=4,
        execution_stop_reason='tool_budget_reserved')
    reply = comparison_text([entry('普通房有窗。')], delivery_status=status)
    assert '比较尚未完成' in reply and '4条线索只完成2条' in reply
    assert '核查额度已用完' in reply
    assert '不能把未查的线索视为更差' in reply


def test_complete_current_scope_does_not_claim_inventory_optimum_or_add_more_work():
    entries = [entry('普通房有窗有冷气。'), entry('普通房有窗没有冷气。')]
    status = ComparisonDeliveryStatus(status='complete', reason='current_scope_checked')
    assert '比较尚未完成' not in comparison_text(entries, delivery_status=status)
    plan = presentation_plan(entries, [room_comparison_facets(e[0]) for e in entries], ())
    assert plan.material_features == ('air_conditioning',)


def test_complete_aircon_period_and_extra_use_charge_are_delivered():
    first = entry('普通房 Includes aircon 8hrs per night (extra aircon hours $5/hour)。')
    before = room_comparison_facets(first[0])
    for purpose in ('decision', 'owned', 'retained'):
        reply = comparison_text([first, entry('普通房无冷气。')], purpose=purpose)
        assert '8hrs per night (extra aircon hours $5/hour)' in reply
    assert room_comparison_facets(first[0]) == before


def test_aircon_night_only_window_is_not_reduced_to_presence():
    first = entry('普通房有空调（仅限晚上10点至早上6点使用）。')
    for purpose in ('decision', 'owned', 'retained'):
        reply = comparison_text([first, entry('普通房无冷气。')], purpose=purpose)
        assert '仅限晚上10点至早上6点使用' in reply


def test_bilingual_additional_qualifier_is_not_lost_as_a_duplicate():
    first = entry('普通房冷气(晚上睡觉开8小时)。Includes aircon (night time 8hrs on timer)。')
    reply = comparison_text([first, entry('普通房无冷气。')])
    assert '8小时' in reply and '8hrs' not in reply
    assert 'on timer' in reply


def test_additional_pre_quantity_fee_is_not_lost_as_a_bilingual_duplicate():
    first = entry('普通房冷气(晚上睡觉开8小时)。Aircon extra $5 for night time 8hrs。')
    reply = comparison_text([first, entry('普通房无冷气。')])
    assert 'extra $5 for night time 8hrs' in reply


def test_completed_route_batch_does_not_claim_four_of_four_are_unfinished():
    from api.services.candidate_pool import ComparisonDeliveryStatus
    from api.services.rental_advice_comparison import _coverage_text
    status = ComparisonDeliveryStatus(status='partial', requested_count=4, checked_count=4,
        reason='comparison_evidence_incomplete')
    chinese = _coverage_text(status, chinese=True)
    english = _coverage_text(status, chinese=False)
    assert '只完成4' not in chinese and '报价证据仍不完整' in chinese
    assert 'Only 4/4' not in english and 'price evidence remains incomplete' in english

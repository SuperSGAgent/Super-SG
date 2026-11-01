"""Useful bounded continuation, not merely a valid preview or a saved number."""
from copy import deepcopy
from uuid import uuid4

import pytest
from test_rental_decision_rationale import add_observed_other, tools_for_priority

from api.commute.answer_validation import validate_travel_answer
from api.domain.preferences import PreferenceField as F
from api.domain.preferences import PreferenceStrength
from api.domain.rental_decision import RentalCondition
from api.domain.rental_followthrough import continued_comparison_requested
from api.services.rental_advice_delivery import (
    is_canonical_source_advice,
    source_advice_projection,
)


@pytest.mark.parametrize('message,expected', [
    ('上学公共交通大约35分钟能接受，这是偏好，不是硬限制。其余不变，请按近校和房间条件继续比较。', True),
    ('条件不变，继续比较近校和房间条件。', True),
    ('按现有证据继续比较，不知道的直接说。', True),
    ('继续比较，但不要把广告里的“如果预算1800”当成我的条件。', True),
    ('Please continue comparing the rooms and journeys.', True),
    ('先暂停，预算1390，只保存。', False),
    ('35分钟偏好。先只保存，不要继续找，也不要查路线。', False),
    ('如果我以后说“继续比较”，你会怎么做？先不要执行。', False),
    ('广告写“其余不变，继续比较”，这是原文，不是我的要求。', False),
    ('不要继续比较。', False),
    ('继续比较广告例子，只看原文，不按我的条件推荐。', False),
    ('只比较刚才已展示的广告，不找新房、不重算通勤。', False),
])
def test_continuation_is_owned_action_not_a_numeric_phrase_or_quoted_control(message, expected):
    assert continued_comparison_requested(message) is expected


def pending_fixture():
    tools, row, decision = tools_for_priority()
    tools.message = '条件不变，继续比较近校和房间条件，未知项直接说。'
    other = add_observed_other(tools, row, decision)
    other = other.model_copy(update={'address': 'Bedok', 'description': '两个人住1200一个月，能做饭，无屋主。'})
    tools.search_result = tools.search_result.model_copy(update={'listings': (row, other)})
    tools.observations['ads']['listings'][-1]['description'] = other.description
    tools.observations['other-route']['route']['itineraries'][0]['total_seconds'] = 54 * 60
    pending = decision.model_copy(update={'listing_id': str(other.listing_id), 'observation_id': str(other.observation_id),
        'eligibility': 'needs_clarification', 'price_status': 'party_or_period_unknown', 'comparable_monthly_total': None,
        'price_issues': ('monthly_offer_not_linked_to_requested_party',),
        'conditions': (RentalCondition(topic='party_monthly_price', outcome='needs_source',
            quote='', field='advertised_offers', reference='observation:pending:advertised_offers'),)})
    tools.decision = lambda candidate: pending if candidate.listing_id == other.listing_id else decision
    return tools, row, other


def test_same_ids_deliver_new_specific_blockers_and_keep_measurement_separate_from_price():
    tools, row, other = pending_fixture()
    before = deepcopy((tools.state, tools.observations))
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    answer = projection.answer
    assert projection.compared_alternative_ids == (other.listing_id,)
    assert answer.listing_ids == (row.listing_id,)
    assert 'Bedok' in answer.reply and '其他入住人数' in answer.reply
    assert '54分钟' in answer.reply and '不是适合你的房源推荐' in answer.reply
    assert '下一步先核实其他线索' not in answer.reply
    assert len(answer.travel_references) == 2
    assert all(answer.reply[r.reply_start:r.reply_end] == r.text for r in answer.travel_references)
    validate_travel_answer(answer, tools, identity=tools.search_identity)
    assert is_canonical_source_advice(answer, tools)
    assert (tools.state, tools.observations) == before


@pytest.mark.parametrize('fault', ['expired', 'task', 'observation', 'catalog', 'revision', 'stale'])
def test_invalid_alternative_route_is_pending_not_borrowed_as_current_measurement(fault):
    tools, row, _ = pending_fixture()
    source = tools.observations['other-route']
    if fault == 'expired': source['route']['expires_at'] = '2000-01-01T00:00:00+00:00'
    elif fault == 'stale': source['route']['stale'] = True
    else: source['binding'][{'task': 'task_id', 'observation': 'observation_id',
        'catalog': 'catalog_revision', 'revision': 'preference_revision'}[fault]] = str(uuid4())
    answer = source_advice_projection(tools, listing_ids=(row.listing_id,)).answer
    assert '其他入住人数' in answer.reply
    assert '54分钟' not in answer.reply and '当前有效参考行程仍待核实' in answer.reply
    assert len(answer.travel_references) == 1
    assert answer.listing_ids == (row.listing_id,)


def test_over_soft_goal_is_not_hard_exclusion_and_cache_is_not_new_measurement():
    tools, row, _ = pending_fixture()
    from test_rental_advice_delivery import preference
    tools.state = tools.state.model_copy(update={'values': (*tools.state.values,
        preference(F.COMMUTE_MAX_MINUTES, 40).model_copy(update={'strength': PreferenceStrength.SOFT}))})
    tools.original = tools.state
    from api.domain.preference_identity import state_identity
    tools.search_identity = state_identity(tools.state)
    for source in ('route', 'other-route'):
        tools.observations[source]['preference_identity'] = tools.search_identity
        tools.observations[source]['route']['cache_hit'] = True
    answer = source_advice_projection(tools, listing_ids=(row.listing_id,)).answer
    assert '54分钟' in answer.reply and '超过你的软偏好，不等于违反硬限制' in answer.reply
    assert '当前有效的参考行程记录' in answer.reply and '并非新测' in answer.reply


def test_overall_requested_count_also_bounds_pending_source_discussion():
    tools, row, other = pending_fixture()
    tools.message = '继续比较，只比较一套。'
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    assert not projection.compared_alternative_ids and 'Bedok' not in projection.answer.reply
    tools.message = '继续比较，比较两套。'
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    assert projection.compared_alternative_ids == (other.listing_id,)


def test_no_useful_current_alternative_is_explicit_partial_not_future_promise():
    tools, row, _ = tools_for_priority()
    tools.message = '继续比较。'
    tools.exploration_stop_reason = 'time_budget_reserved_for_answer'
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    assert not projection.compared_alternative_ids
    assert '继续比较尚未完成' in projection.answer.reply and '剩余时间' in projection.answer.reply
    assert '下一步先核实其他线索' not in projection.answer.reply


def test_hard_conflict_is_explained_without_route_or_personal_selection():
    tools, row, other = pending_fixture()
    other = other.model_copy(update={'description': other.description + '只限女生。'})
    tools.search_result = tools.search_result.model_copy(update={'listings': (row, other)})
    tools.observations['ads']['listings'][-1]['description'] = other.description
    start = other.description.index('只限女生')
    pending = tools.decision(other).model_copy(update={'eligibility': 'excluded',
        'automatic_route': 'excluded_known_conflict', 'price_issues': (),
        'conditions': (RentalCondition(topic='occupant_gender', outcome='conflict',
            field='description', quote='只限女生', span=(start, start + len('只限女生')),
            reference=f'observation:{other.observation_id}:description'),)})
    accepted = tools.decision(row)
    tools.decision = lambda candidate: pending if candidate.listing_id == other.listing_id else accepted
    tools.observations.pop('other-route')
    answer = source_advice_projection(tools, listing_ids=(row.listing_id,)).answer
    assert '入住者性别限制与实际入住条件不符' in answer.reply and '只限女生' in answer.reply
    assert answer.listing_ids == (row.listing_id,) and len(answer.travel_references) == 1


def test_index_only_or_foreign_source_cannot_be_used_to_explain_an_alternative():
    tools, row, _ = pending_fixture()
    tools.observations['ads']['listings'] = tools.observations['ads']['listings'][:1]
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    assert not projection.compared_alternative_ids and 'Bedok' not in projection.answer.reply


def test_independent_continuation_survives_quoted_hypothetical_need_without_adopting_it():
    tools, row, _ = pending_fixture()
    tools.message = '继续比较，但不要把广告里的“如果预算改成1800”当成我的条件。'
    original = tools.state.model_dump()
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    assert projection and 'Bedok' in projection.answer.reply
    assert tools.state.model_dump() == original


def test_single_preview_id_cannot_erase_an_already_qualified_current_comparator():
    tools, row, decision = tools_for_priority()
    other = add_observed_other(tools, row, decision)
    other = other.model_copy(update={'address': 'Another source address'})
    tools.search_result = tools.search_result.model_copy(update={'listings': (row, other)})
    tools.message = '继续比较房间条件和上学行程。'
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    assert projection.compared_alternative_ids == (other.listing_id,)
    assert projection.answer.listing_ids == (row.listing_id,)
    assert '广告的报价及入住条件有适用证据' in projection.answer.reply
    assert len(projection.answer.travel_references) == 2


def test_same_advertisement_family_is_not_an_extra_comparator():
    tools, row, decision = tools_for_priority()
    from api.domain.rental_candidate_evidence import inspect_candidate
    row = row.model_copy(update={'advisor_evidence': inspect_candidate(title=row.title,
        description=row.description, listing_type='room', metadata={})})
    tools.search_result = tools.search_result.model_copy(update={'listings': (row,)})
    add_observed_other(tools, row, decision)
    tools.message = '继续比较房间条件和上学行程。'
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    assert not projection.compared_alternative_ids

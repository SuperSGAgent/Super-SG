"""Source-pending comparison closes honestly without changing candidate fit."""
from copy import deepcopy

import pytest
from test_route_work_restriction import original_f3_two_source_tools

from api.domain.rental_decision import RentalCondition
from api.services.conversation_agent import validate_answer
from api.services.rental_completion import blocked_answer, completion_gap
from api.services.rental_progressive_gate import current_plan
from api.services.rental_source_verification import source_verification_projection
from api.services.rental_task_lifecycle import next_required_action


def source_tools():
    tools, _ids = original_f3_two_source_tools()
    rows = tuple(row.model_copy(update={'title': f'Source {index}', 'address': f'Unique address {index}'})
        for index, row in enumerate(tools.search_result.listings))
    tools.search_result = tools.search_result.model_copy(update={'listings': rows})
    from api.domain.rental_decision import (
        CandidateAssessmentContext,
        assess_candidate,
        assessment_input,
    )
    from api.domain.screening import ScreeningCriterion
    context = CandidateAssessmentContext(state=tools.state, requested_rental_mode='shared',
        owner_id=tools.user_id, task_id=str(tools.task_id), context_epoch='0',
        reports=tools.user_reports, catalog_revision='catalog-current', criteria=(
            ScreeningCriterion(criterion_id='preference:lease.term', type='lease.term',
                target='一年', kind='HARD'),))
    decisions = {row.listing_id: assess_candidate(assessment_input(row), context) for row in rows}
    tools.decision = lambda row: decisions[row.listing_id]
    for item in tools.observations['ads']['listings']:
        row = next(row for row in rows if str(row.listing_id) == item['listing_id'])
        item['source_excerpt'] = row.description
    tools.task_state = tools.task_state.model_copy(update={'progressive': current_plan(tools),
        'coverage': tools.task_state.coverage.model_copy(update={'listing_ids': ()})})
    tools.source_consultation_refs = ()
    return tools, decisions


def test_source_gap_fallback_names_actual_lease_gap_not_missing_commute():
    tools, _ = source_tools()
    answer = blocked_answer(tools, 'RENTAL.SELECTED_COMMUTE_NOT_ATTEMPTED')
    assert '租期' in answer.reply and '尚未完成到目的地的通勤比较' not in answer.reply
    assert not answer.listing_ids and '不是全市场无房' in answer.reply


def test_current_full_read_two_offer_preview_is_useful_but_not_fit_or_goal_complete():
    tools, decisions = source_tools()
    before = deepcopy(decisions)
    view = source_verification_projection(tools)
    assert view is not None
    answer = view.answer
    assert len(answer.listing_ids) == 2 and answer.citations == ('ads',)
    assert 'S$980' in answer.reply and 'S$1180' in answer.reply and '租期' in answer.reply
    assert '不是适合你的推荐' in answer.reply and '任务尚未完成' in answer.reply
    assert not answer.route_plans and not answer.travel_references
    assert decisions == before
    assert completion_gap(answer, tools) is None
    validate_answer(answer, tools)
    compiled = next_required_action(tools, tools_remaining=1, seconds_remaining=30,
        tokens_remaining=30000, permissions={'listing:search', 'commute:query'})
    assert compiled.call is None and 'TASK.SOURCE_VERIFICATION_REQUIRED' in compiled.blockers


@pytest.mark.parametrize('mutation', ['excluded', 'needs_user', 'price_unknown', 'foreign_source',
    'stale_observation', 'index_only', 'paused', 'different_owner'])
def test_no_pending_preview_from_conflict_unknown_price_or_unbound_scope(mutation):
    tools, decisions = source_tools()
    if mutation in {'excluded', 'needs_user', 'price_unknown'}:
        for key, decision in decisions.items():
            if mutation == 'excluded':
                decisions[key] = decision.model_copy(update={'eligibility': 'excluded',
                    'automatic_route': 'excluded_known_conflict'})
            elif mutation == 'needs_user':
                decisions[key] = decision.model_copy(update={'conditions': (*decision.conditions,
                    RentalCondition(topic='occupant_gender', outcome='needs_user', quote='', field='description', reference='source'))})
            else:
                decisions[key] = decision.model_copy(update={'price_status': 'party_or_period_unknown',
                    'comparable_monthly_total': None})
    elif mutation == 'foreign_source':
        tools.observations['ads']['binding']['task_id'] = 'foreign'
    elif mutation == 'stale_observation':
        for row in tools.observations['ads']['listings']:
            row['observation_id'] = 'old'
    elif mutation == 'index_only':
        for row in tools.observations['ads']['listings']:
            row.pop('source_excerpt')
        tools.observations['ads']['candidate_index'] = tools.observations['ads'].pop('listings')
    elif mutation == 'paused':
        tools.task_state = tools.task_state.model_copy(update={'search_paused': True})
    else:
        tools.task_state = tools.task_state.model_copy(update={'owner_id': 'foreign'})
    assert source_verification_projection(tools) is None


def test_finalizer_and_cards_keep_pending_canonical_decision_and_partial_status():
    from api.services.recommendations import RecommendationService
    from api.services.rental_completion import finalize_task_turn
    tools, decisions = source_tools()
    answer, _state, completion = finalize_task_turn(tools)
    assert len(answer.listing_ids) == 2 and completion['status'] == 'partial'
    assert all(goal['status'] != 'delivered' for goal in completion['goals'])
    assert tools.source_verification_delivery is not None
    for row in tools.search_result.listings:
        decision = decisions[row.listing_id]
        projected = RecommendationService._project_listing(row, decision,
            source_only=False, allow_source_pending=True)
        card = RecommendationService._candidate(projected, None,
            decision=decision, source_pending_preview=True)
        assert decision.eligibility == 'needs_clarification'
        assert card.category == 'needs_confirmation' and card.why_suitable is None
        assert card.route_evidence_id is None and not card.listing.match_reasons
        assert card.listing.screening.overall_hard_outcome == 'UNKNOWN'
        assert '租期' in card.next_verification
    forged = answer.model_copy(update={'reply': answer.reply + '\n这两间已确定全部符合，马上入住。'})
    with pytest.raises(ValueError):
        validate_answer(forged, tools)


def test_index_only_verification_uses_existing_read_call_budget_not_route_permission():
    tools, _ = source_tools()
    for row in tools.observations['ads']['listings']:
        row.pop('source_excerpt')
    tools.observations['ads']['candidate_index'] = tools.observations['ads'].pop('listings')
    compiled = next_required_action(tools, tools_remaining=1, seconds_remaining=30,
        tokens_remaining=30000, permissions={'listing:search', 'commute:query'})
    assert compiled.call.tool == 'listings.detail'
    assert compiled.call.listing_id in tools.observed_listing_ids
    exhausted = next_required_action(tools, tools_remaining=0, seconds_remaining=30,
        tokens_remaining=30000, permissions={'listing:search', 'commute:query'})
    assert exhausted.call is None and 'TASK.TOOL_BUDGET_EXHAUSTED' in exhausted.blockers


def test_presentation_limit_closes_with_specific_partial_no_source_claims(monkeypatch):
    from api.services import rental_advice_delivery
    from api.services.rental_completion import finalize_task_turn
    tools, _ = original_f3_two_source_tools()
    def limited(tools, *, listing_ids, **kwargs):
        if listing_ids:
            raise rental_advice_delivery.AdvicePresentationLimit('ANSWER.SOURCE_PRESENTATION_LIMIT')
    monkeypatch.setattr(rental_advice_delivery, 'source_advice_projection', limited)
    answer, state, completion = finalize_task_turn(tools)
    assert not answer.listing_ids and not answer.citations
    assert '回复长度限制' in answer.reply and '不是通勤查询失败' in answer.reply
    assert completion['status'] == 'partial'
    assert 'ANSWER.SOURCE_PRESENTATION_LIMIT' in state.execution_blockers


def test_raw_title_does_not_launder_wrong_party_price_or_unmeasured_travel_into_heading():
    tools, decisions = source_tools()
    # Preserve the same raw source and producer proof while giving the source
    # title unrelated price/travel claims; the heading must not echo the title.
    from api.domain.rental_decision import (
        CandidateAssessmentContext,
        assess_candidate,
        assessment_input,
    )
    from api.domain.screening import ScreeningCriterion
    rows = tuple(row.model_copy(update={'title': '两人总价9000，走到学校5分钟'})
                 for row in tools.search_result.listings)
    context = CandidateAssessmentContext(state=tools.state, requested_rental_mode='shared',
        owner_id=tools.user_id, task_id=str(tools.task_id), catalog_revision='catalog-current',
        criteria=(ScreeningCriterion(criterion_id='lease', type='lease.term', target='一年', kind='HARD'),))
    decisions.update({row.listing_id: assess_candidate(assessment_input(row), context) for row in rows})
    tools.search_result = tools.search_result.model_copy(update={'listings': rows})
    view = source_verification_projection(tools)
    assert view is not None
    assert '9000' not in view.answer.reply and '5分钟' not in view.answer.reply
    assert '两人总价' not in view.answer.reply
    validate_answer(view.answer, tools)


def test_explicit_rejection_never_leaks_into_source_preview_and_restore_is_reversible():
    from api.domain.preference_identity import state_identity
    tools, _ = source_tools()
    original = tools.state
    first, second = tools.search_result.listings
    feedback = original.consultation.listing_feedback.model_copy(update={
        'revision': 1, 'rejected_listing_ids': (first.listing_id,)})
    tools.state = original.model_copy(update={'consultation': original.consultation.model_copy(
        update={'listing_feedback': feedback})})
    tools.search_identity = state_identity(tools.state)
    view = source_verification_projection(tools)
    assert view is not None and view.answer.listing_ids == (second.listing_id,)
    tools.state = tools.state.model_copy(update={'consultation': tools.state.consultation.model_copy(
        update={'listing_feedback': feedback.model_copy(update={
            'rejected_listing_ids': (first.listing_id, second.listing_id)})})})
    tools.search_identity = state_identity(tools.state)
    assert source_verification_projection(tools) is None
    tools.state = original
    tools.search_identity = state_identity(original)
    assert set(source_verification_projection(tools).answer.listing_ids) == {first.listing_id, second.listing_id}


def test_user_question_defers_pending_cards_without_granting_fit():
    from api.services.rental_completion import finalize_task_turn
    tools, decisions = source_tools()
    for key, decision in decisions.items():
        decisions[key] = decision.model_copy(update={'conditions': (*(c for c in decision.conditions if c.outcome != 'needs_source'),
            RentalCondition(topic='pets', outcome='needs_user', quote='No pets',
                field='description', reference='source'))})
    tools.task_state = tools.task_state.model_copy(update={'progressive': current_plan(tools)})
    assert tools.task_state.progressive.action == 'ask_user'
    before = deepcopy(decisions)
    answer, _, completion = finalize_task_turn(tools)
    assert not answer.listing_ids and not answer.citations
    assert '宠物' in answer.reply and 'S$980' not in answer.reply
    assert completion['status'] == 'partial'
    assert tools.source_verification_delivery is None
    assert tools.delivered_progressive_question is not None
    assert answer.reply == tools.delivered_progressive_question.text
    assert decisions == before
    validate_answer(answer, tools)
    tools.fresh_discovery_ids = (tools.search_result.listings[1].listing_id,)
    assert source_verification_projection(tools) is None


def test_tenant_question_does_not_attach_unrelated_pending_ads():
    tools, decisions = source_tools()
    rows = tools.search_result.listings
    for index, row in enumerate(rows):
        decision = decisions[row.listing_id]
        decisions[row.listing_id] = decision.model_copy(update={'conditions': (
            RentalCondition(topic='pets' if index else 'visitors', outcome='needs_user',
                quote='No pets' if index else 'No visitors', field='description', reference='source'),)})
    plan = current_plan(tools)
    assert plan.question.topic == 'pets'
    projection = source_verification_projection(tools)
    assert projection is None
    assert str(rows[0].listing_id) not in plan.question.candidate_ids

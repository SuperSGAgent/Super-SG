"""Decision outcomes, not model prose; provider acceptance is separate."""
from test_advisor_ranking import candidate, inventory, preferences
from test_candidate_refinement import setup
from test_rental_advice_delivery import preference
from test_rental_progressive_contract import decision

from api.domain.advisor_ranking import rank_search_result
from api.domain.preferences import ListingFeedbackContext, PreferenceState
from api.domain.rental_progressive import progressive_plan
from api.services.rental_refinement import refinement_question


def test_interest_breaks_equal_fit_tie_but_cannot_promote_unknown_or_failure():
    state = preferences()
    a = candidate('SOFT_MATCH', 'SOFT_MATCH', state=state)
    b = candidate('SOFT_MATCH', 'SOFT_MATCH', state=state)
    unknown = candidate('UNKNOWN', 'UNKNOWN', state=state)
    state.consultation.listing_feedback = ListingFeedbackContext(
        liked_listing_ids=(b.listing_id, unknown.listing_id))
    result = rank_search_result(state, inventory(a, unknown, b))
    assert result.listings[0].listing_id == b.listing_id
    assert result.listings[-1].listing_id == unknown.listing_id
    hard = preferences(hard=True)
    failed = candidate('HARD_PASS', 'HARD_FAIL', state=hard)
    hard.consultation.listing_feedback = ListingFeedbackContext(liked_listing_ids=(failed.listing_id,))
    assert not rank_search_result(hard, inventory(failed)).listings


def test_soft_fallback_preserves_high_priority_and_original_requirements():
    state = preferences(cooking='primary', bath='nice_to_have')
    before = state.model_dump_json()
    cook = candidate('SOFT_MATCH', 'SOFT_MISS', state=state)
    bath = candidate('SOFT_MISS', 'SOFT_MATCH', state=state)
    state.consultation.listing_feedback = ListingFeedbackContext(liked_listing_ids=(bath.listing_id,))
    after_feedback = state.model_dump_json()
    result = rank_search_result(state, inventory(bath, cook))
    assert result.listings[0].listing_id == cook.listing_id
    assert all(r.advisor_group == 'alternative' for r in result.listings)
    assert state.model_dump_json() == after_feedback
    assert PreferenceState.model_validate_json(before).values == state.values


def test_restriction_question_prefers_unlocking_choices_over_sensitive_fixed_order():
    gender = decision('只招女生，不允许宠物，不可煮')
    cooking = decision('不可煮')
    plan = progressive_plan([gender, cooking], PreferenceState())
    assert plan.question.topic == 'cooking'
    assert plan.question.optional


def test_refinement_can_continue_beyond_two_rounds_without_repeating(monkeypatch):
    from api.domain.normalization import FieldStatus
    tools, rows, decisions = setup(monkeypatch)
    rows = [r.model_copy(update={'cooking_allowed': i % 2 == 0,
        'landlord_resident': i < 2,
        'field_statuses': {**r.field_statuses, 'cooking_allowed': FieldStatus.PRESENT,
                           'landlord_resident': FieldStatus.PRESENT}}) for i, r in enumerate(rows)]
    fields = []
    for _ in range(4):
        q = refinement_question(tools, rows, decisions)
        assert q and q.target_fields[0] not in fields
        fields.append(q.target_fields[0])
        tools.progressive_question_history += (q.signature,)
        tools.state.values += (preference(q.target_fields[0], True),)
    assert len(set(fields)) == 4
    assert refinement_question(tools, rows, decisions) is None


def test_final_selection_uses_same_soft_and_feedback_order():
    from dataclasses import replace
    from decimal import Decimal

    from api.domain.rental_portfolio_selection import (
        PortfolioOption,
        SelectionObjective,
        select_portfolio,
    )
    a = PortfolioOption(key='meets', monthly_household_sgd=Decimal(900), reference_minutes=15)
    b = replace(a, key='compromise', liked=True, soft_compromise=(0, 0, 1))
    assert select_portfolio([b, a], SelectionObjective(priority='balanced', count=1)).selected_ids == ('meets',)
    b = replace(b, soft_compromise=(0, 0, 0))
    assert select_portfolio([a, b], SelectionObjective(priority='balanced', count=1)).selected_ids == ('compromise',)
    b = replace(b, compatible=False)
    assert select_portfolio([b, a], SelectionObjective(priority='balanced', count=1)).selected_ids == ('meets',)


def test_soft_disclosure_names_actual_miss_and_never_calls_unknown_a_compromise():
    from api.services.rental_soft_compromises import compromise_text
    state = preferences()
    row = candidate('SOFT_MATCH', 'SOFT_MISS', state=state)
    text = compromise_text(row.candidate_assessment)
    assert '独立卫生间' in text and '并非完全匹配' in text and '做饭' not in text
    row = candidate('UNKNOWN', 'UNKNOWN', state=state)
    assert compromise_text(row.candidate_assessment) == ''

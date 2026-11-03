"""Coherent same-party rents and explicit source occupancy arrangements."""
from decimal import Decimal
from uuid import uuid4

import pytest

from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.rental_decision import (
    CandidateAssessmentContext,
    CandidateAssessmentInput,
    assess_candidate,
)
from api.domain.rental_offer_comparison import offer_comparison_view
from api.services.rental_advice_comparison import comparison_text


def state(party=1):
    return PreferenceState(values=[
        PreferenceValue(field='household.occupants', value=party, strength='hard',
            source_message_id='current', evidence_text=f'{party}人入住'),
        PreferenceValue(field='budget.max_monthly_sgd', value=3000, strength='hard',
            source_message_id='current', evidence_text='月租最多3000'),
    ])


def entry(description, *, title='独享普通房', rent=1200, limit=2, current=None):
    current = current or state()
    raw = CandidateAssessmentInput(listing_id=str(uuid4()), observation_id=str(uuid4()),
        title=title, description=description, monthly_rent_sgd=Decimal(rent),
        max_occupants=limit, advisor_evidence=inspect_candidate(title=title,
            description=description, listing_type='room', metadata={}))
    context = CandidateAssessmentContext(state=current, owner_id='owner', task_id='task',
        requested_rental_mode='shared', reports=())
    decision = assess_candidate(raw, context)
    return raw, decision, 'source', None, None


def pair():
    return [entry('普通房，1人：$1200/月；2人：$1500/月。'),
        entry('可租房间（仅限一人入住）：小房间：$980/月。',
            title='独享小房间', rent=980, limit=1)]


def test_paired_price_and_occupancy_arrangements_have_current_coherent_proofs():
    entries = pair()
    first, second = [offer_comparison_view(e[0], e[1], state()) for e in entries]
    assert first and second
    assert first.monthly_amount == 1200 and second.monthly_amount == 980
    assert first.alternative_party_terms and not first.single_only_terms
    assert second.single_only_terms and not second.alternative_party_terms
    quotations = []
    reply = comparison_text(entries, state=state(), quotation_occurrences=quotations)
    assert '同为1人入住' in reply and 'S$1200/月' in reply and 'S$980/月' in reply
    assert '人数报价安排也不同' in reply and '1500' in reply and '仅限一人' in reply
    assert '不是含所有费用' in reply and '入住资格' in reply
    assert {q.listing_id for q in quotations} == {e[0].listing_id for e in entries}
    for q in quotations:
        assert reply[q.reply_start:q.reply_end] == q.text
        row = next(e[0] for e in entries if e[0].listing_id == q.listing_id)
        assert getattr(row, q.field)[q.source_start:q.source_end] == q.text


@pytest.mark.parametrize('purpose', ['decision', 'owned', 'retained'])
def test_all_existing_pair_producers_use_same_typed_view(purpose):
    reply = comparison_text(pair(), state=state(), purpose=purpose)
    assert '同为1人入住' in reply and '人数报价安排也不同' in reply


def test_source_facet_only_scope_does_not_gain_unrequested_offer_comparison():
    reply = comparison_text(pair(), state=state(), source_facets_only=True)
    assert '同为' not in reply and '人数报价' not in reply


@pytest.mark.parametrize('mutation', ['listing', 'observation', 'price', 'source', 'state', 'identity'])
def test_foreign_stale_or_changed_decisions_cannot_publish_offer_facts(mutation):
    row, decision, *_ = pair()[0]
    current = state()
    if mutation == 'listing':
        decision = decision.model_copy(update={'listing_id': str(uuid4())})
    elif mutation == 'observation':
        decision = decision.model_copy(update={'observation_id': str(uuid4())})
    elif mutation == 'price':
        decision = decision.model_copy(update={'comparable_monthly_total': Decimal(1)})
    elif mutation == 'source':
        row = row.model_copy(update={'description': row.description + ' changed'})
    elif mutation == 'state':
        current = state(2)
    else:
        decision = decision.model_copy(update={'assessment_identity': 'old-producer'})
    assert offer_comparison_view(row, decision, current) is None


def test_no_other_party_quote_does_not_mean_single_occupancy_only():
    e = entry('普通房，1人：$1200/月。', limit=None)
    view = offer_comparison_view(e[0], e[1], state())
    assert view and not view.single_only_terms and not view.alternative_party_terms


def test_another_room_party_price_cannot_become_selected_room_flexibility():
    e = entry('小房间1人：$980/月；另有普通房2人：$1500/月。',
        title='独享小房间', rent=980)
    view = offer_comparison_view(e[0], e[1], state())
    assert view is None or not view.alternative_party_terms


def test_same_observation_never_becomes_two_choices():
    e = pair()[0]
    reply = comparison_text([e, e], state=state())
    assert '同为1人入住' not in reply and '人数报价安排也不同' not in reply


def test_unknown_price_party_or_period_cannot_enter_paired_price_view():
    e = entry('普通房$1200，另询双人报价。')
    assert offer_comparison_view(e[0], e[1], state()) is None


def test_projection_is_read_only_and_never_upgrades_unknown_fit_or_costs():
    entries = pair()
    before = [(e[0].model_dump(mode='json'), e[1].model_dump(mode='json')) for e in entries]
    comparison_text(entries, state=state())
    assert before == [(e[0].model_dump(mode='json'), e[1].model_dump(mode='json')) for e in entries]


def test_english_same_party_and_original_quote_binding():
    reply = comparison_text(pair(), state=state(), chinese=False)
    assert 'same 1-person' in reply and 'not final all-in costs' in reply
    assert 'another party size for the same room' in reply


def test_anonymous_reassessment_does_not_supply_owned_comparison_authority():
    row, decision, *_ = pair()[0]
    anonymous = assess_candidate(row, decision.assessment_context.model_copy(update={
        'owner_id': None, 'task_id': None}))
    assert offer_comparison_view(row, anonymous, state()) is None


def test_ambiguous_alternative_prices_are_not_selected_to_make_a_difference():
    e = entry('普通房，1人：$1200/月；2人：$1500/月；2人：$1600/月。')
    view = offer_comparison_view(e[0], e[1], state())
    assert view is None or not view.alternative_party_terms


def test_normalized_single_limit_without_literal_source_never_becomes_policy():
    e = entry('普通房，1人：$1200/月。', limit=1)
    view = offer_comparison_view(e[0], e[1], state())
    assert view and not view.single_only_terms


def test_explicit_other_room_capacity_cannot_become_an_advertisement_wide_limit():
    e = entry('小房间仅限一人入住，月租$980/月；另有普通房2人$1500/月。',
        title='独享小房间', rent=980)
    view = offer_comparison_view(e[0], e[1], state())
    assert view is None or not view.single_only_terms


def test_changed_single_limit_occurrence_cannot_borrow_another_span():
    row, decision, *_ = pair()[1]
    changed = tuple(c.model_copy(update={'span': (0, 1)})
        if c.topic == 'occupants' else c for c in decision.conditions)
    view = offer_comparison_view(row, decision.model_copy(update={'conditions': changed}), state())
    assert view and not view.single_only_terms


def test_foreign_limit_reference_cannot_be_reissued_as_current_source_proof():
    row, decision, *_ = pair()[1]
    changed = tuple(c.model_copy(update={'reference': 'observation:foreign:description'})
        if c.topic == 'occupants' else c for c in decision.conditions)
    view = offer_comparison_view(row, decision.model_copy(update={'conditions': changed}), state())
    assert view and not view.single_only_terms

"""Independent gold through existing accepted-state and shared eligibility, not facet-only."""
import json
from decimal import Decimal
from pathlib import Path

import pytest
from test_model_preferences import apply
from test_rental_decision_pipeline import room

from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.rental_amenity_requirements import assess_accepted_amenities
from api.domain.rental_decision import decision_evidence

GOLD = json.loads((Path(__file__).parent/'fixtures/accepted_hard_amenity_gold.json').read_text())


def accepted_state(case):
    values = []
    for pref in case['accepted_current_requirements']:
        values.append(PreferenceValue(field=pref['field'], value=pref['value'], strength=pref['strength'],
            source_message_id='actual', evidence_text=pref.get('evidence_text', str(pref['value']))))
    if any('selected_offer' in source for source in case['selected_offers']):
        values.append(PreferenceValue(field='household.occupants', value=1, strength='hard',
            source_message_id='actual', evidence_text='一个人住'))
    return PreferenceState(values=tuple(values))


@pytest.mark.parametrize('case', GOLD['cases'], ids=lambda case: case['id'])
def test_preimplementation_gold_through_common_rental_decision(case):
    state = accepted_state(case)
    for source in case['selected_offers']:
        description = source['description']
        r = room(title='', description=description, price=Decimal(600) if 'selected_offer' in source else None)
        assessments = assess_accepted_amenities(r, state)
        if case['id'] in {'A03', 'A04', 'A10'}:
            assert not assessments
            continue
        expected = case['expected'].get('amenity_disposition', case['expected'].get('overall_amenity_disposition'))[source['id']]
        hard = state.values[0].strength == 'hard'
        outcomes = [assessment.outcome for assessment in assessments]
        combined = 'conflict' if 'conflict' in outcomes else 'needs_source' if 'needs_source' in outcomes else 'pass'
        if not hard:
            assert {'pass':'soft_match', 'conflict':'soft_miss', 'needs_source':'soft_unknown'}[combined] == expected
        else:
            assert combined == expected, (case['id'], source['id'], assessments)
        decision = decision_evidence(r, state)
        conditions = [c for c in decision.conditions if c.topic == 'room_amenity']
        assert bool(conditions) is hard
        if hard:
            assert [condition.outcome for condition in conditions] == outcomes
            for condition in conditions:
                if condition.span:
                    assert getattr(r, condition.field)[slice(*condition.span)] == condition.quote
            if combined == 'conflict':
                assert decision.eligibility == 'excluded'
        if case['id'] == 'A08' and source['id'] == 'A':
            assert decision.eligibility == 'excluded'
            assert any(c.topic in {'cooking','landlord_resident'} and c.outcome == 'conflict' for c in decision.conditions)


@pytest.mark.parametrize('message', GOLD['cases'][3]['unaccepted_reported_or_hypothetical_variants'] + [
    '卧室有冷气比较好但不是必须', '不需要空调', '没有空调也可以',
])
def test_unowned_nonactual_or_optional_cannot_save_hard_room_amenity(message):
    with pytest.raises(ValueError, match='amenity|positive'):
        apply(message, [('amenities', '卧室必须有冷气', 'hard', message)])


def test_actual_owned_amenity_save_and_soft_strength_reuse_existing_contract():
    actual = '卧室必须有冷气'
    assert apply(actual, [('amenities', actual, 'hard', actual)]).values[0].value == actual
    optional = '有冷气比较好但不是必须'
    assert apply(optional, [('amenities', optional, 'soft', optional)]).values[0].strength == 'soft'


def test_unexplained_additional_amenity_not_dropped_and_other_screening_unknown_not_erased():
    state = apply('卧室必须有冷气和游泳池', [('amenities', '卧室必须有冷气和游泳池', 'hard', '卧室必须有冷气和游泳池')])
    assessments = assess_accepted_amenities(room(description='房间有冷气'), state)
    assert [a.outcome for a in assessments] == ['pass', 'needs_source']
    assert decision_evidence(room(description='房间有冷气'), state).eligibility != 'eligible'


@pytest.mark.parametrize('message', [
    '帮弟弟找，实际入住的是他，他必须有空调',
    '实际入住的是妹妹，她必须有冷气',
])
def test_adopted_actual_renter_amenity_is_owned_not_third_party_report(message):
    state = apply(message, [('amenities', '必须有空调' if '空调' in message else '必须有冷气', 'hard', message)])
    assert state.values[0].field == 'amenities'


def test_explicit_usage_denial_is_not_24_hour_permission():
    state = apply('必须有冷气并允许全天24小时使用', [('amenities', '必须有冷气并允许全天24小时使用', 'hard', '必须有冷气并允许全天24小时使用')])
    r = room(description='房间有空调，不允许全天24小时使用。')
    assert assess_accepted_amenities(r, state)[1].outcome == 'conflict'


@pytest.mark.parametrize('actual', [True, False])
def test_registered_business_staging_uses_same_owned_amenity_admission(actual):
    from api.domain.conversation_agent import ConversationContext
    from api.domain.rental_need_changes import RentalNeedChanges
    from api.services.conversation_tools import ConversationTools
    message = '卧室必须有冷气' if actual else '广告写着卧室必须有冷气'
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),message=message,message_id='current')
    try:
        call = RentalNeedChanges(amenities_preference='卧室必须有冷气',
            evidence_clauses={'amenities_preference':0}).to_action(message)
        tools.execute(call)
    except ValueError:
        assert not actual
    assert bool(tools.state.values) is actual



def test_partial_facility_bridge_cannot_erase_existing_hard_fail_for_unexplained_component():
    from test_advisor_ranking import candidate

    from api.domain.advisor_ranking import evaluate_screened_candidate
    state = apply('必须有冷气并允许全天24小时使用和游泳池', [('amenities','必须有冷气并允许全天24小时使用和游泳池','hard','必须有冷气并允许全天24小时使用和游泳池')])
    r = candidate(cook='HARD_FAIL')
    existing = r.screening.decisions[0].model_copy(update={'criterion_id':'preference:amenities','type':'amenities'})
    r = r.model_copy(update={'description':'房间有空调，只允许使用8小时。','screening':r.screening.model_copy(update={'decisions':(existing,)})})
    assert evaluate_screened_candidate(state,r,catalog_revision='test').group == 'excluded'


def test_foreign_cooking_failure_cannot_be_relabelled_as_source_proven_pool_failure():
    from test_advisor_ranking import candidate

    from api.domain.advisor_ranking import evaluate_screened_candidate
    state = apply('必须有冷气和游泳池', [('amenities', '必须有冷气和游泳池', 'hard', '必须有冷气和游泳池')])
    row = candidate(cook='HARD_FAIL')
    foreign = row.screening.decisions[0].model_copy(update={
        'criterion_id': 'preference:amenities', 'type': 'amenities'})
    row = row.model_copy(update={'description': '房间有空调。',
        'screening': row.screening.model_copy(update={'decisions': (foreign,)})})
    result = evaluate_screened_candidate(state, row, catalog_revision='test')
    assert result.group == 'needs_verification'
    assert result.group != 'verified'  # Unknown pool cannot be cleared by AC.

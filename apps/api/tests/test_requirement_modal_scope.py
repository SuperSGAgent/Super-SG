"""Actual correctly proposed preference, negated modality, field attribution."""
import json
from pathlib import Path

import pytest

from api.domain.conversation_agent import ConversationContext
from api.domain.preferences import (
    PreferencePatchError,
    PreferenceState,
    explicit_strength,
)
from api.domain.rental_need_changes import RentalNeedChanges
from api.domain.requirement_semantics import assertion_modality
from api.services.conversation_tools import ConversationTools

GOLD = json.loads((Path(__file__).parent/'fixtures/rental_modal_scope_gold.json').read_text())


@pytest.mark.parametrize('clause', [
    '有窗更好但不是必须','有窗最好但并非必须','有窗加分但非必须','有窗更好但不必须',
    '有窗更好，不必强求','有窗更好但无需强求','有窗更好但无须强求',
    'a window would be nice but not required','a window is not mandatory',
    'a window is non-mandatory','a window is not a must',
])
def test_negation_of_obligation_is_not_an_affirmed_hard_requirement(clause):
    strength, conflict = explicit_strength(clause)
    assert strength == 'soft' and not conflict
    evidence = assertion_modality(clause)
    assert not evidence.hard_spans
    assert all(clause[start:end] for start,end in evidence.negated_obligation_spans)


@pytest.mark.parametrize('clause', ['必须有窗','必须不能做饭','不能超过通勤上限且必须坐公交',
    'I must not bring visitors','a private bathroom is a must','只能一个人住'])
def test_obligatory_negative_property_or_positive_obligation_stays_hard(clause):
    assert explicit_strength(clause) == ('hard', False)


def test_captured_correct_soft_preference_is_accepted_and_not_downgraded_to_note():
    original = GOLD['soft_window_operation']
    assert original['strength'] == 'soft' and original['evidence_text'] == '有窗更好但不是必须'
    message = GOLD['soft_window_message']
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id='actual')
    change = RentalNeedChanges(amenities_preference='有窗', soft_fields=['amenities_preference'],
        evidence_clauses={'amenities_preference':1})
    tools.execute(change.to_action(message))
    saved = next(v for v in tools.state.values if v.field.value == 'amenities')
    assert saved.value == '有窗' and saved.strength == 'soft'
    assert saved.evidence_text == original['evidence_text']


@pytest.mark.parametrize('scoped', [False, True])
def test_budget_obligation_does_not_leak_into_window_bonus(scoped):
    message = '预算必须不超过1500，有窗更好但不是必须'
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id='actual')
    change = RentalNeedChanges(budget_ceiling_sgd=1500, amenities_preference='有窗',
        soft_fields=['amenities_preference'], evidence_clauses={
            'budget_ceiling_sgd':0,'amenities_preference':1} if scoped else {})
    tools.execute(change.to_action(message))
    values = {v.field.value:v for v in tools.state.values}
    assert values['budget.max_monthly_sgd'].value == 1500
    assert values['budget.max_monthly_sgd'].strength == 'hard'
    assert values['amenities'].strength == 'soft'


@pytest.mark.parametrize('message', ['不必有窗','无需有窗','无须有窗','a window is not required'])
def test_cancelled_feature_does_not_become_a_positive_bonus(message):
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id='actual')
    with pytest.raises(PreferencePatchError):
        tools.execute(RentalNeedChanges(amenities_preference='有窗', soft_fields=['amenities_preference']).to_action(message))
    assert not tools.state.values


def test_unrelated_affirmed_hard_and_soft_still_conflict_in_an_unattributed_clause():
    assert explicit_strength('必须有独卫而有窗更好')[1]
    assert explicit_strength('不是最好而是必须') == ('hard', False)

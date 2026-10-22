import pytest
from pydantic import ValidationError

from api.domain.rental_need_changes import FIELDS, RentalNeedChanges


def test_month_bounds_budget_household_and_soft_bonus_are_mechanical_not_guessed():
    message = '一家三口整租至少两房，2027年2月入住，预算最多5000，独卫加分'
    change = RentalNeedChanges(occupants=3, rental_mode='whole_unit', minimum_bedrooms=2,
        move_in_month='2027-02', budget_ceiling_sgd=5000,
        private_bathroom_required=True, soft_fields=['private_bathroom_required'])
    action = change.to_action(message)
    values = {op.f.value: op for op in action.operations}
    assert values['move_in.date_range'].v == {'earliest': '2027-02-01', 'latest': '2027-02-28'}
    assert values['budget.max_monthly_sgd'].s.value == 'hard'
    assert values['household.occupants'].v == 3
    assert values['private_bathroom.required'].s.value == 'soft'
    assert all(op.q == message for op in action.operations)
    assert 'rental.privacy' not in values
    assert set(RentalNeedChanges.model_fields) >= set(FIELDS)


def test_false_is_an_explicit_cancellation_while_none_is_noop():
    action = RentalNeedChanges(private_bathroom_required=False).to_action('独卫不用强求')
    assert len(action.operations) == 1 and action.operations[0].v is False
    assert not RentalNeedChanges().to_action('NUS在哪里').operations


@pytest.mark.parametrize('data', [
    {'occupants': 'two'}, {'cooking_required': 'false'}, {'move_in_month': '2027-13'},
    {'budget_ceiling_sgd': -1}, {'sql': 'DROP'},
])
def test_bad_types_values_and_unknown_tools_are_rejected(data):
    with pytest.raises(ValidationError):
        RentalNeedChanges.model_validate(data)


@pytest.mark.parametrize('data', [
    {'budget_ceiling_sgd': 1000, 'soft_fields': ['budget_ceiling_sgd']},
    {'occupants': 2, 'clear_fields': ['occupants']},
    {'move_in_month': '2027-02', 'move_in_date': '2027-02-01'},
    {'soft_fields': ['private_bathroom_required']},
])
def test_conflicting_update_contracts_do_not_choose_an_alternative_meaning(data):
    with pytest.raises(ValueError):
        RentalNeedChanges.model_validate(data).to_action('测试原话')


def test_json_and_native_transports_share_business_meaning_and_keep_history_clears_explicit():
    from api.domain.rental_need_changes import ConversationWireStep
    step = ConversationWireStep.model_validate({'action': 'tools', 'calls': [
        {'tool': 'preferences.propose', 'budget_ceiling_sgd': 1500, 'school': 'SMU',
         'clear_fields': ['destination.frequent', 'visit_frequency']},
        {'tool': 'listings.search'}]})
    canonical = step.canonical('改为SMU，上限1500，取消原先常去地点和频率')
    assert canonical.calls[1].tool == 'listings.search'
    removed = {o.f.value for o in canonical.calls[0].operations if o.o == 'remove'}
    assert removed == {'destination.frequent', 'commute.frequency'}


def test_conflicting_business_json_is_diagnosed_not_an_unhandled_conversion_error():
    from types import SimpleNamespace

    from api.domain.rental_need_changes import ConversationWireStep
    from api.llm.contracts import GenerationResult, GenerationUsage, LLMRuntimeError
    from api.services.conversation_transport import json_step
    generated = SimpleNamespace(value=ConversationWireStep.model_validate({'action': 'tools', 'calls': [
        {'tool': 'preferences.propose', 'occupants': 2, 'clear_fields': ['occupants']}]}),
        generation=GenerationResult(content='{}', model='mock', usage=GenerationUsage(total_tokens=20)))
    with pytest.raises(LLMRuntimeError) as error:
        json_step(generated, message='我们两个人')
    assert error.value.generation.usage.total_tokens == 20

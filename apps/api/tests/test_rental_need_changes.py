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
    cancel = RentalNeedChanges(mrt_preference=False).to_action('不要求靠地铁')
    assert cancel.operations[0].o == 'remove'
    assert cancel.operations[0].f.value == 'transit.mrt'


@pytest.mark.parametrize('window', [
    {'latest': '2026-11-30'}, {'earliest': '2027-02-15'},
    {'earliest': '2027-02-15', 'latest': '2027-03-02'},
])
def test_one_sided_dates_are_not_expanded_and_window_replaces_old_state(window):
    from api.domain.conversation_agent import ConversationContext
    from api.domain.preferences import PreferenceState
    from api.services.conversation_tools import ConversationTools
    from api.services.rental_search import search_request_for_preferences

    message = '重新考虑入住窗口，原始日期以当前明确窗口为准'
    t = ConversationTools(ConversationContext(preferences=PreferenceState()),
                          message=message, message_id='window')
    t.execute(RentalNeedChanges(move_in_month='2027-01').to_action(message))
    t.execute(RentalNeedChanges(move_in_window=window).to_action(message))
    value = next(v.value for v in t.state.values if v.field.value == 'move_in.date_range')
    assert {k: v for k, v in value.items() if v is not None} == window
    request = search_request_for_preferences(t.state, infer_legacy_evidence=False)
    if 'earliest' in window:
        actual = next(c for c in request.criteria if c.type == 'move_in.date_range')
        assert actual.target == window
    deadlines = [c.target for c in request.criteria if c.type == 'latest_acceptable_availability_date']
    assert [str(d) for d in deadlines] == ([window['latest']] if 'latest' in window else [])


@pytest.mark.parametrize('data', [
    {'move_in_window': {'earliest': '2027-03-01', 'latest': '2027-02-01'}},
    {'move_in_window': {}},
    {'move_in_window': {'earliest': '2027-02-30'}},
])
def test_invalid_windows_do_not_become_notes_or_silent_alternate_dates(data):
    with pytest.raises(ValidationError):
        RentalNeedChanges.model_validate(data)


def test_mixed_window_and_month_is_rejected_without_choosing_one():
    with pytest.raises(ValueError, match='CHOOSE_MONTH_OR_EXACT_DATE_OR_WINDOW'):
        RentalNeedChanges(move_in_month='2027-02', move_in_window={
            'earliest': '2027-02-15'}).to_action('原话')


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


def test_ranking_preference_is_soft_and_independent_of_transport_concerns():
    from api.domain.rental_need_changes import RentalNeedChanges
    change=RentalNeedChanges(ranking_priority="price",rental_mode="shared",room_privacy="private_room",context_clause_indices=(2,))
    action=change.to_action("想租单人间，便宜一些，但还希望出行方便")
    values={x.f.value:x for x in action.operations}
    assert values["priority"].v=="price" and values["priority"].s.value=="soft"
    assert values["rental.privacy"].v=="private_room"
    assert action.note_clauses==(2,)
    assert not any(k in values for k in ["location.area","transit.mrt","commute.max_minutes"])


def test_commute_selector_does_not_guess_a_hard_limit_or_change_a_saved_bound():
    import pytest

    from api.domain.rental_need_changes import (
        RentalNeedArgumentError,
        RentalNeedChanges,
    )
    default=RentalNeedChanges(commute_limit_minutes=45).to_action("希望45分钟左右")
    assert next(o for o in default.operations if o.f.value=="commute.max_minutes").s.value=="soft"
    strict=RentalNeedChanges(commute_limit_minutes=40,commute_is_mandatory=True).to_action("最多40分钟，不可超过")
    assert next(o for o in strict.operations if o.f.value=="commute.max_minutes").s.value=="hard"
    soft=RentalNeedChanges(commute_limit_minutes=45,commute_is_mandatory=False).to_action("改成45分钟左右也行")
    assert next(o for o in soft.operations if o.f.value=="commute.max_minutes").s.value=="soft"
    with pytest.raises(RentalNeedArgumentError):RentalNeedChanges(commute_is_mandatory=True).to_action("必须")


def test_omitted_commute_strength_preserves_hard_bound_from_staged_state():
    from api.domain.preferences import PreferenceState, PreferenceValue
    from api.domain.rental_need_changes import RentalNeedChanges
    prior=PreferenceState(values=(PreferenceValue(field="commute.max_minutes",value=40,strength="hard",source_message_id="old",evidence_text="最多40分钟"),))
    change=RentalNeedChanges(commute_limit_minutes=40)
    action=change.to_action("仍然最多40分钟",prior_state=prior)
    assert action.operations[0].s.value=="hard"
    relaxed=RentalNeedChanges(commute_limit_minutes=45,commute_is_mandatory=False).to_action("改成45分钟左右也行",prior_state=prior)
    assert relaxed.operations[0].s.value=="soft"

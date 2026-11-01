"""Request-local literal reuse is not an assessment or authorization cache."""
import json
from pathlib import Path
from uuid import uuid4

import pytest

from api.domain import rental_decision as decision
from api.domain.conversation_agent import ConversationContext
from api.domain.preferences import PreferenceState
from api.domain.rental_need_changes import RentalNeedChanges, resolve_need_changes
from api.domain.rental_progressive import RentalTaskState
from api.domain.rental_user_choices import (
    memoized_report_literal,
    user_choice_projection_scope,
)
from api.services.conversation_tools import ConversationTools


def test_original_natural_proposal_uses_actual_group_writer_without_repair():
    fixture = json.loads((Path(__file__).parent / 'fixtures' / 'source31_natural_proposal.json').read_text())
    message = fixture['message']
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='current', user_id=uuid4(), task_id=uuid4(),
        task_protocol='rental-task-context-v2')
    tools.task_state = RentalTaskState(version='rental-task-checkpoint-v2',
        owner_id=str(tools.user_id), task_id=str(tools.task_id), run_id=str(uuid4()),
        message_id=tools.message_id, epoch=tools.context_epoch_start_turn, base_revision=0)
    resolution = resolve_need_changes(RentalNeedChanges.model_validate(fixture['changes']), message,
        prior_state=tools.state, **tools.current_renter_actor_binding())
    checked = tools.validated_requirement_resolution(resolution)
    assert not checked.rejected_targets, checked.issues
    assert tools.state.values == ()
    tools.execute(checked.accepted_action, session=None, provider=None)
    values = {v.field.value: v for v in tools.state.values}
    assert values['household.occupants'].value == 1
    assert values['budget.max_monthly_sgd'].value == 1250
    assert values['landlord_resident.accepted'].value is True
    assert tools.state.profile.value == 'professional'
    for value in values.values():
        assert message[slice(*value.evidence_span)] == value.evidence_text


@pytest.mark.parametrize('value', [None, 'male', 'female'])
def test_literal_values_including_none_are_reused_and_scope_does_not_leak(value):
    calls = []
    def producer(reports, *, accepted=()):
        calls.append((reports, accepted))
        return value
    with user_choice_projection_scope():
        for _ in range(50):
            assert memoized_report_literal(producer, ('one',), accepted=('two',)) == value
        with user_choice_projection_scope():
            assert memoized_report_literal(producer, ('one',), accepted=('two',)) == value
        assert len(calls) == 1
    with user_choice_projection_scope():
        assert memoized_report_literal(producer, ('one',), accepted=('two',)) == value
    assert len(calls) == 2


def test_order_and_report_accepted_partitions_are_independent_keys():
    calls = []
    def producer(reports, *, accepted=()):
        calls.append((tuple(reports), tuple(accepted)))
        return str(calls[-1])
    with user_choice_projection_scope():
        values = [memoized_report_literal(producer, reports, accepted=accepted)
            for reports, accepted in [(('a', 'b'), ()), (('b', 'a'), ()),
                (('a',), ('b',)), (('b',), ('a',)), ((), ('a', 'b')), ((), ('b', 'a'))]]
        assert len(set(values)) == len(calls) == 6
        assert memoized_report_literal(producer, ('a',), accepted=('b',)) == values[2]
        assert len(calls) == 6


@pytest.mark.parametrize('inputs', [('a' * 32769,), {'a': 1}, 'literal-not-a-sequence'])
def test_oversized_or_unstable_inputs_bypass_without_truncation(inputs):
    calls = []
    def producer(reports, *, accepted=()):
        calls.append(reports)
    with user_choice_projection_scope():
        memoized_report_literal(producer, inputs)
        memoized_report_literal(producer, inputs)
    assert len(calls) == 2 and all(r is inputs for r in calls)


def test_exception_is_not_cached_and_outer_scope_resets_after_failure():
    calls = []
    def producer(reports, *, accepted=()):
        calls.append(None)
        if len(calls) == 1:
            raise ValueError('original producer error')
        return 'male'
    with pytest.raises(ValueError), user_choice_projection_scope():
        memoized_report_literal(producer, ('a',))
    with user_choice_projection_scope():
        assert memoized_report_literal(producer, ('a',)) == 'male'
        assert memoized_report_literal(producer, ('a',)) == 'male'
    assert len(calls) == 2


@pytest.mark.parametrize('reports,accepted', [
    (('我是马来西亚男生。',), ()),
    (('我自己找房。',), ('我是女生',)),
    (('我是男生。', '更正，实际入住的是妹妹，一个女生，不是我住。'), ()),
    (('朋友说她是女生。',), ()),
    (('假设我是男生，会怎样？',), ()),
    (('我不是男生，也没有确认入住者性别。',), ()),
])
def test_real_producer_matches_uncached_literal_result(reports, accepted):
    expected = decision._uncached_reported_roommate(reports, accepted=accepted)
    with user_choice_projection_scope():
        assert decision.reported_roommate(reports, accepted=accepted) == expected
        assert decision.reported_roommate(reports, accepted=accepted) == expected

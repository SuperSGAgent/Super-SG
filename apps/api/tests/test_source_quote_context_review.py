"""Review eligibility is not acceptance of an overbroad source-goal quote."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_task_context_correction import merge, prepare
from test_task_correction_contract import setup
from test_task_purpose_v2_binding import proposal

from api.services.conversation_transport import (
    TaskUnderstandingRejectionV2,
    TaskUnderstandingV2,
    decode_understanding_v2,
)

ORIGINAL = json.loads((Path(__file__).parent / 'fixtures/original_M26_fee_source_question.json').read_text())
MESSAGE = ORIGINAL['message']
SHORT = '哪些是广告原文已经写明的，哪些还需要问屋主？'
FIXED = ORIGINAL['rejected']['task_context']['goals'][0]['quote'][7:]
CODE = ORIGINAL['rejection']


def source_case(message=MESSAGE, raw=None):
    tools, _ = setup(message, trip=False)
    base = TaskUnderstandingV2.model_validate(raw or ORIGINAL['rejected'])
    return tools, base


def test_original_span_stays_rejected_but_existing_context_review_is_available_without_writes():
    tools, base = source_case()
    before = deepcopy((tools.state, tools.patch, tools.task_state))
    with pytest.raises(TaskUnderstandingRejectionV2) as caught:
        decode_understanding_v2(base, message=MESSAGE)
    assert caught.value.validation_issues == ({'path': 'task_context.goals.0.quote', 'reason': CODE},)
    assert caught.value.typed_base is None  # Never an accepted parent or goal.
    assert caught.value.context_correction_base is base
    prepared = prepare(tools, base, CODE)
    assert prepared is not None and set(prepared.wire_model.model_fields) == {'task_context'}
    fixed = base.task_context.model_dump(mode='json')
    fixed['goals'][0]['quote'] = FIXED
    result = merge(tools, prepared, {'task_context': fixed})
    assert result.merged_understanding.reply == base.reply
    assert result.merged_understanding.changes is None
    assert result.merged_understanding.task_context.goals[0].quote == FIXED
    assert (tools.state, tools.patch, tools.task_state) == before
    with pytest.raises(TaskUnderstandingRejectionV2):
        merge(tools, prepared, {'task_context': base.task_context.model_dump(mode='json')})


@pytest.mark.parametrize('message, quote', [
    ('朋友问：“哪些是广告原文已经写明的，哪些还需要问屋主？”', '哪些是广告原文已经写明的，哪些还需要问屋主？'),
    ('不要解释哪些是广告原文已经写明的。', '解释哪些是广告原文已经写明的'),
    ('假如决定租它，就解释哪些是广告原文已经写明的。', '解释哪些是广告原文已经写明的'),
    ('关于这套，朋友问哪些是广告原文已经写明的。', '关于这套，朋友问哪些是广告原文已经写明的'),
    ('朋友问：“哪些是广告原文已经写明的？”现在请解释租房押金。', '哪些是广告原文已经写明的？'),
    ('哪些是广告原文已经写明的？算了，不用回答这个问题。', '哪些是广告原文已经写明的？'),
])
def test_no_independent_owned_request_inside_rejected_occurrence_never_mints_review(message, quote):
    tools, base = source_case(message, {'task_context': proposal(quote, 'source_inspection')})
    assert prepare(tools, base, CODE) is None


def test_repeated_quote_uses_exact_rejected_occurrence_not_neighboring_current_one():
    quote = '哪些是广告原文已经写明的'
    message = f'朋友问：“{quote}”。我现在请你解释{quote}。'
    raw = proposal(quote, 'source_inspection')
    raw['goals'][0]['occurrence'] = 0
    tools, base = source_case(message, {'task_context': raw})
    assert prepare(tools, base, CODE) is None


@pytest.mark.parametrize('change', ['kind', 'ids', 'count', 'control', 'outside_original', 'original_text'])
def test_review_cannot_expand_original_goal_fields_count_control_or_quote_scope(change):
    tools, base = source_case()
    prepared = prepare(tools, base, CODE)
    assert prepared is not None
    fixed = base.task_context.model_dump(mode='json')
    fixed['goals'][0]['quote'] = FIXED
    if change == 'kind':
        fixed['goals'][0]['kind'] = 'explanation'
    elif change == 'ids':
        fixed['goals'][0]['listing_ids'] = ['invented-source']
    elif change == 'count':
        fixed['goals'].append(deepcopy(fixed['goals'][0]))
    elif change == 'control':
        fixed.update(control='pause', control_quote='不要找新广告')
    elif change == 'outside_original':
        fixed['goals'][0]['quote'] = '这一轮只解释已有依据'
    else:
        fixed['goals'][0]['original_text'] = False
    with pytest.raises(ValueError):
        merge(tools, prepared, {'task_context': fixed})


def test_source_quote_checkpoint_restores_same_rejected_scope_and_refuses_stale_owner():
    from dataclasses import replace

    from api.services import rental_task_lifecycle as lifecycle
    from api.services.rental_task_correction import merge_task_correction
    tools, base = source_case()
    lifecycle.set_task_correction(tools, prepare(tools, base, CODE))
    record = lifecycle.task_correction_checkpoint(tools)
    lifecycle.set_task_correction(tools, None)
    lifecycle.restore_task_correction(tools, record)
    prepared = tools._task_correction
    assert prepared.classification == CODE
    fixed = base.task_context.model_dump(mode='json')
    fixed['goals'][0]['quote'] = FIXED
    assert merge(tools, prepared, {'task_context': fixed}).merged_understanding.task_context.goals[0].quote == FIXED
    with pytest.raises(ValueError, match='STALE_BINDING'):
        merge_task_correction(prepared, {'task_context': fixed}, message=MESSAGE,
            current_binding=replace(prepared.binding, epoch=99), preference_state=tools.state,
            actor_context=tools.current_renter_actor_binding()['actor_context'],
            preflight_resolution=tools.validated_requirement_resolution, task_state=tools.task_state)


def test_valid_short_quote_cannot_drop_original_fee_question_topics():
    tools, base = source_case()
    prepared = prepare(tools, base, CODE)
    fixed = base.task_context.model_dump(mode='json')
    fixed['goals'][0]['quote'] = SHORT
    # This quote is independently current, but it omits the proposed fees
    # question. Recovery eligibility is not permission to discard that topic.
    decode_understanding_v2({'task_context': fixed}, message=MESSAGE)
    with pytest.raises(ValueError, match='SOURCE_QUESTION_OMISSION'):
        merge(tools, prepared, {'task_context': fixed})


def test_sibling_goal_cannot_donate_an_omitted_source_question_topic():
    raw = deepcopy(ORIGINAL['rejected'])
    sibling = deepcopy(raw['task_context']['goals'][0])
    sibling['quote'] = FIXED
    raw['task_context']['goals'].append(sibling)
    tools, base = source_case(raw=raw)
    prepared = prepare(tools, base, CODE)
    assert prepared is not None
    fixed = base.task_context.model_dump(mode='json')
    fixed['goals'][0]['quote'] = SHORT
    # The complete second goal retains every fee globally, not for goal zero.
    with pytest.raises(ValueError, match='SOURCE_QUESTION_OMISSION'):
        merge(tools, prepared, {'task_context': fixed})


@pytest.mark.parametrize('field, value', [
    ('changes', {'occupants': 2}),
    ('place', {'tool': 'places.lookup', 'query': 'NUS'}),
    ('journey', {'tool': 'journey.plan', 'origin': 'Bugis', 'destination': 'NUS'}),
])
def test_structural_source_review_cannot_carry_another_component(field, value):
    tools, base = source_case()
    # Non-null components are never hidden behind a source-quote correction.
    raw = base.model_dump(mode='json')
    raw[field] = value
    candidate = TaskUnderstandingV2.model_validate(raw)
    assert prepare(tools, candidate, CODE) is None

"""Owned history remains scoped; material completion is not prose equality."""
from copy import copy, deepcopy
from dataclasses import replace

import pytest
from test_rental_response_delivery import historical_fixture

from api.domain.rental_candidate_evidence import inspect_candidate
from api.services.conversation_agent import bind_execution_evidence, validate_answer
from api.services.rental_response_delivery import (
    is_retained_response,
    rationale_material_comparison_delivered,
    rationale_needs_current_comparison,
    rationale_question_occurrence,
    retained_response_answer,
)


def scoped_history(*, disclosed=True):
    tools, row, other = historical_fixture()
    tools.message = '为何保留刚才这套？资料不足就问我一个有用的问题。'
    tools.search_paused = False
    tools.baseline_listing_ids = (row.listing_id,)
    view = copy(tools.retained_response_evidence.view)
    description = other.description + '这间普通房有空调，空调每天限用8小时。'
    other = other.model_copy(update={'description': description,
        'advisor_evidence': inspect_candidate(title=other.title,
            description=description, listing_type='room', metadata={})})
    view.search_result = view.search_result.model_copy(update={'listings': (row, other) if disclosed else (row,)})
    view.observations = deepcopy(view.observations)
    view.observations['ads']['listings'][-1]['description'] = description
    tools.retained_response_evidence = replace(tools.retained_response_evidence, view=view)
    tools.search_result = tools.search_result.model_copy(update={'listings': (row,)})
    tools.search_is_partial = True
    return tools, row, other


def test_complete_disclosed_historical_comparison_keeps_original_proofs_and_avoids_redundant_read():
    tools, _, _ = scoped_history()
    before = deepcopy(tools.retained_response_evidence.view.observations)
    answer = retained_response_answer(tools)
    assert {ref.minutes for ref in answer.travel_references} == {31, 54}
    assert '有空调' in answer.reply and '每天限用8小时' in answer.reply
    assert '已测参考行程比' in answer.reply and '其他入住人数' in answer.reply
    assert not answer.listing_ids and '不是新的适合推荐' in answer.reply
    assert rationale_material_comparison_delivered(answer, tools)
    assert not rationale_needs_current_comparison(tools)
    assert rationale_question_occurrence(answer, tools).delivered_in(answer.reply)
    validate_answer(bind_execution_evidence(answer, tools), tools)
    assert tools.retained_response_evidence.view.observations == before


def test_hidden_old_tool_read_is_not_historical_comparison_or_complete_goal():
    tools, _, _ = scoped_history(disclosed=False)
    answer = retained_response_answer(tools)
    assert is_retained_response(answer, tools)
    assert 'Bedok' not in answer.reply and '54分钟' not in answer.reply and '有空调' not in answer.reply
    assert '具体取舍比较尚未完成' in answer.reply
    assert not rationale_material_comparison_delivered(answer, tools)
    assert rationale_needs_current_comparison(tools)
    assert rationale_question_occurrence(answer, tools).delivered_in(answer.reply)
    tools.search_is_partial = False
    assert not rationale_needs_current_comparison(tools)


@pytest.mark.parametrize('fault', ['owner', 'task', 'epoch', 'reset', 'hypothetical', 'quoted', 'exact'])
def test_historical_scope_controls_do_not_grant_source_or_comparison_authority(fault):
    tools, _, _ = scoped_history()
    if fault == 'owner': tools.retained_response_evidence = replace(tools.retained_response_evidence, owner_id='foreign')
    elif fault == 'task': tools.task_id = 'foreign'
    elif fault == 'epoch': tools.context_epoch_start_turn = 2
    elif fault == 'reset': tools.context_reset = True
    elif fault == 'hypothetical': tools.message = '如果以后让我解释为什么保留这套，先不要执行。'
    elif fault == 'quoted': tools.message = '广告说“为何保留这套”，不是我的要求。'
    else: tools.message = '为何保留这套？只比较刚才两套广告，不找新房不算路。'
    assert retained_response_answer(tools) is None


@pytest.mark.parametrize('fault', ['expired', 'endpoint', 'party', 'hard_need'])
def test_changed_real_route_context_is_not_rebound_but_old_source_facts_stay_historical(fault):
    from test_rental_advice_delivery import preference

    from api.domain.preferences import PreferenceField as F
    tools, _, _ = scoped_history()
    if fault == 'expired':
        for name in ('route', 'other-route'):
            tools.retained_response_evidence.view.observations[name]['route']['expires_at'] = '2000-01-01T00:00:00+00:00'
    else:
        field, value = {'endpoint': (F.DESTINATION_SCHOOL, 'NTU'),
            'party': (F.HOUSEHOLD_OCCUPANTS, 2), 'hard_need': (F.COOKING_REQUIRED, True)}[fault]
        tools.state = tools.state.model_copy(update={'values': tuple(
            item for item in tools.state.values if item.field != field) + (preference(field, value),)})
    answer = retained_response_answer(tools)
    assert answer and not answer.travel_references and '不能作为当前参考' in answer.reply
    assert '有空调' in answer.reply and '其他入住人数' in answer.reply
    assert '不是新的适合推荐' in answer.reply
    validate_answer(bind_execution_evidence(answer, tools), tools)

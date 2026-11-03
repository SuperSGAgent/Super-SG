"""Original USED failures are development evidence, never replacement firsts."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_core38_answer_price_scope import factual_tools
from test_core42_saved_budget_acknowledgement import with_budget
from test_original_source_selector_frame import case

from api.domain.conversation_agent import AgentStep
from api.domain.rental_followthrough import valid_response_request_quote
from api.domain.rental_price_evidence import monthly_claims
from api.domain.rental_progressive import bind_task_proposal_v2
from api.services.rental_price_validation import validate_advertised_monthly_prices
from api.services.rental_task_lifecycle import reconcile_goal_scope


def original_case(prefix):
    data = json.loads((Path(__file__).parent / 'fixtures' /
        'original_C34_used_F_O_delivery_failures.json').read_text())
    return next(value for key, value in data['cases'].items() if key.startswith(prefix))


def test_original_source_only_durable_pause_rejection_is_correct_not_a_bug():
    turn = original_case('O2')[-1]
    with pytest.raises(ValueError, match='CONTROL_NOT_CURRENT_USER_REQUEST'):
        bind_task_proposal_v2(turn['proposals'][0]['proposal']['task_context'], message=turn['message'])


@pytest.mark.parametrize('index', [1, 2])
def test_original_unchanged_corrections_keep_known_unknown_source_explanation(index):
    turn = original_case('O2')[-1]
    proposal = turn['proposals'][index]['proposal']['task_context']
    before = json.dumps(proposal, ensure_ascii=False)
    bound = bind_task_proposal_v2(proposal, message=turn['message'])
    assert bound.control == 'unchanged' and len(bound.goals) == len(proposal['goals'])
    assert all(goal.listing_ids == ('a42cdc30-44e1-452b-a603-e85700480af2',) for goal in bound.goals)
    assert json.dumps(proposal, ensure_ascii=False) == before


def scoped_original(*, picked=0, prefix='', intervening=''):
    tools, ids, _ = case()
    turn = original_case('O2')[-1]
    message = turn['message'].replace('。它有没有', '。' + intervening + '它有没有', 1)
    tools.message = prefix + message
    proposal = deepcopy(turn['proposals'][1]['proposal']['task_context'])
    for goal in proposal['goals']:
        goal['listing_ids'] = [str(ids[picked])]
    return tools, ids, bind_task_proposal_v2(proposal, message=tools.message)


def test_all_split_explanations_use_one_complete_original_first_frame_not_three_defaults():
    tools, ids, purpose = scoped_original()
    before = purpose.model_dump()
    accepted, scope = reconcile_goal_scope(tools, purpose)
    assert len(accepted.goals) == 4 and scope == {str(ids[0])}
    assert not tools.task_state.unresolved_goal_obligations
    assert purpose.model_dump() == before and tools.task_state.search_paused


@pytest.mark.parametrize('picked', [1, 2])
def test_original_explanation_frame_never_repairs_a_wrong_nonempty_model_id(picked):
    tools, _, purpose = scoped_original(picked=picked)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, purpose)


@pytest.mark.parametrize('intervening', ['顺便讨论一下晚饭。', '只解释刚才第二条广告。'])
def test_explanation_cannot_skip_a_topic_change_or_conflicting_read_frame(intervening):
    tools, ids, purpose = scoped_original(intervening=intervening)
    accepted, scope = reconcile_goal_scope(tools, purpose)
    assert [goal.kind for goal in accepted.goals] == ['source_inspection']
    assert scope == {str(ids[0])} and tools.task_state.unresolved_goal_obligations


@pytest.mark.parametrize('prefix', ['房东说：', '假如', '不要'])
def test_full_original_explanation_frame_keeps_foreign_hypothetical_denial_scope(prefix):
    with pytest.raises(ValueError):
        tools, _, purpose = scoped_original(prefix=prefix)
        reconcile_goal_scope(tools, purpose)


def delivered_original_source():
    from test_source_question_delivery import fixture

    from api.services.rental_completion import compose_task_auxiliaries
    from api.services.rental_source_consultation import source_consultation_quote

    tools, row = fixture()
    turn = original_case('O2')[-1]
    tools.message = turn['message']
    tools.source_consultation_refs = ({'listing_id': str(row.listing_id),
        'title': row.title, 'display_sequence': '1', 'latest_turn_sequence': '1',
        'previously_selected': 'true', 'presentation_role': 'selected'},)
    raw = deepcopy(turn['proposals'][1]['proposal']['task_context'])
    for goal in raw['goals']:
        goal['listing_ids'] = [str(row.listing_id)]
    accepted, _ = reconcile_goal_scope(tools, bind_task_proposal_v2(raw, message=tools.message))
    tools.task_state = tools.task_state.model_copy(update={'purpose': accepted})
    return tools, compose_task_auxiliaries(source_consultation_quote(tools), tools)


def test_actual_canonical_source_explanation_is_proven_without_retained_fit_response():
    from api.services.rental_response_delivery import is_retained_response
    from api.services.rental_source_consultation import (
        source_explanation_delivery_complete,
    )

    tools, answer = delivered_original_source()
    assert not is_retained_response(answer, tools)
    goals = [goal for goal in tools.task_state.purpose.goals if goal.kind == 'explanation']
    assert len(goals) == 3
    assert all(source_explanation_delivery_complete(answer, tools, goal) for goal in goals)


@pytest.mark.parametrize('fault', ['omitted_answer', 'invented_suffix', 'no_citations',
    'no_listings', 'wrong_goal_id', 'ordinary_explanation', 'failed_read'])
def test_read_or_plausible_text_alone_never_proves_source_explanation(fault):
    from api.services.rental_source_consultation import (
        source_explanation_delivery_complete,
    )

    tools, answer = delivered_original_source()
    goal = tools.task_state.purpose.goals[-1]
    if fault == 'omitted_answer':
        answer = answer.model_copy(update={'reply': '已读取广告，稍后说明。'})
    elif fault == 'invented_suffix':
        answer = answer.model_copy(update={'reply': answer.reply + '房东已经同意入住。'})
    elif fault == 'no_citations':
        answer = answer.model_copy(update={'citations': ()})
    elif fault == 'no_listings':
        answer = answer.model_copy(update={'listing_ids': ()})
    elif fault == 'wrong_goal_id':
        goal = goal.model_copy(update={'listing_ids': ('foreign',)})
    elif fault == 'ordinary_explanation':
        tools.message = '请解释通勤方式。'
        goal = goal.model_copy(update={'quote': tools.message, 'span': (0, len(tools.message))})
    else:
        for observation in tools.observations.values():
            observation['status'] = 'failed'
    assert not source_explanation_delivery_complete(answer, tools, goal)


def test_unrendered_source_question_is_not_vacuously_delivered_by_canonical_excerpt():
    from api.services.rental_completion import compose_task_auxiliaries
    from api.services.rental_source_consultation import (
        source_consultation_quote,
        source_explanation_delivery_complete,
    )

    tools, _ = delivered_original_source()
    question = '它附近有多少超市？'
    tools.message = '先只解释刚才那份结果里的第一条广告。' + question
    source = tools.task_state.purpose.goals[0]
    explanation = tools.task_state.purpose.goals[-1].model_copy(update={
        'quote': question, 'span': (tools.message.index(question), len(tools.message))})
    tools.task_state = tools.task_state.model_copy(update={'purpose':
        tools.task_state.purpose.model_copy(update={'goals': (source, explanation)})})
    answer = compose_task_auxiliaries(source_consultation_quote(tools), tools)
    assert not source_explanation_delivery_complete(answer, tools, explanation)


def delivered_question(question):
    from api.services.rental_completion import compose_task_auxiliaries
    from api.services.rental_source_consultation import source_consultation_quote

    tools, _ = delivered_original_source()
    selector = '先只解释刚才那份结果里的第一条广告'
    tools.message = selector + '。' + question
    target = tools.task_state.purpose.goals[0].listing_ids[0]
    raw = {'version': 'rental-task-context-v2', 'control': 'unchanged', 'goals': [
        {'kind': 'source_inspection', 'actor': 'current_user', 'modality': 'request',
            'quote': selector, 'listing_ids': [target], 'original_text': True},
        {'kind': 'explanation', 'actor': 'current_user', 'modality': 'request',
            'quote': question, 'listing_ids': [target]}]}
    bound = bind_task_proposal_v2(raw, message=tools.message)
    accepted, scope = reconcile_goal_scope(tools, bound)
    assert len(accepted.goals) == 2 and scope == {target}
    tools.task_state = tools.task_state.model_copy(update={'purpose': accepted})
    return tools, compose_task_auxiliaries(source_consultation_quote(tools), tools), accepted.goals[-1]


@pytest.mark.parametrize('question', [
    '它有没有明确接受两个人住同一间房，附近有多少超市？',
    '它有没有明确接受两个人住同一间房以及附近有多少超市？',
    '它有没有明确接受两个人住同一间房并且附近有多少超市？',
    '它有没有明确接受两个人住同一间房还是附近有多少超市？',
    '它有没有明确接受两个人住同一间房时去哪里买菜？',
    '写出的月租是两个人合计还是单人价，附近有多少超市？',
    '它有没有明确接受两个人和猫住同一间房？',
    '它有没有明确接受两个人住同一间房但只限不吸烟者？',
])
def test_mixed_supported_and_unrendered_questions_never_disappear_in_completion(question):
    from api.services.rental_source_consultation import (
        source_explanation_delivery_complete,
    )

    tools, answer, goal = delivered_question(question)
    assert not source_explanation_delivery_complete(answer, tools, goal)


@pytest.mark.parametrize('question', [
    '它有没有明确接受两个人住同一间房？',
    '它的月租是不是两个人合计还是单人价？',
    '它有没有明确接受两个人住同一间房，写出的月租是两个人合计还是单人价？',
    '它有没有明确接受两个人住同一间房以及写出的月租是两个人合计还是单人价？',
    '它的月租是不是两个人合计还是单人价，以及它是否明确允许两个人住同一间房？',
    '它的月租是不是两个人合计还是单人价， 以及 它是否明确允许两个人住同一间房？',
    '它有没有明确接受两个人住同一间房，且写出的月租是两个人合计还是单人价？',
])
def test_whole_supported_source_question_keeps_canonical_delivery(question):
    from api.services.rental_source_consultation import (
        source_explanation_delivery_complete,
    )

    tools, answer, goal = delivered_question(question)
    assert source_explanation_delivery_complete(answer, tools, goal)


@pytest.mark.parametrize('quote', ['请解释附近有多少超市',
    '请把已经知道的和仍需向房东确认的部分分开并解释附近有多少超市'])
def test_supported_previous_question_cannot_complete_unknown_conditional_consequent(quote):
    from api.services.rental_completion import compose_task_auxiliaries
    from api.services.rental_source_consultation import (
        source_consultation_quote,
        source_explanation_delivery_complete,
    )

    tools, _, _ = delivered_question('它有没有明确接受两个人住同一间房？')
    tools.message += '如果原文只写了人数，' + quote + '。'
    goal = tools.task_state.purpose.goals[-1].model_copy(update={
        'quote': quote, 'span': (tools.message.index(quote), tools.message.index(quote) + len(quote))})
    answer = compose_task_auxiliaries(source_consultation_quote(tools), tools)
    assert not source_explanation_delivery_complete(answer, tools, goal)


@pytest.mark.parametrize('question', ['写出的月租是两个人合计还是单人价？',
    '它的月租是两个人合计还是单人价？'])
def test_no_question_material_rendered_is_pending_not_a_topic_keyword_pass(question):
    from api.services.rental_source_consultation import (
        source_explanation_delivery_complete,
    )

    tools, answer, goal = delivered_question(question)
    # Keep the diagnostic bare-alternative controls: the legacy presentation
    # speech-act projector does not render these as independent questions.
    # This new completion adapter must not manufacture missing material.
    assert '计价依据' not in answer.reply
    assert not source_explanation_delivery_complete(answer, tools, goal)


@pytest.mark.parametrize('joiner', ['，，', '以及以及', '，以及附近有多少超市，', '，以及'])
def test_empty_or_unknown_question_atoms_are_not_removed_to_force_a_projection(joiner):
    from api.domain.rental_source_questions import complete_source_question_projection

    question = '它有没有明确接受两个人住同一间房' + joiner + '？'
    assert not complete_source_question_projection(question)


@pytest.mark.parametrize('reply', [
    '收到，房租上限改为每月1450新币，其他条件不变；继续暂停查房，不搜索新广告。',
    '租金上限改成每月1450新币，仍暂停找房。',
])
def test_saved_rent_ceiling_is_not_a_listing_offer(reply):
    tools = with_budget(factual_tools(('needs',)), 1450)
    before = tools.state.model_dump()
    assert monthly_claims(reply)  # Preserve the strict raw-source parser.
    validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply), tools)
    assert tools.state.model_dump() == before


@pytest.mark.parametrize('reply', [
    '房租上限改为每月1500新币，其他条件不变。',
    '房租上限改为每月1450新币，这间房已确认可租。',
    '房租上限改为每月1450新币，是主人房的租金。',
    '房租上限改为每月1450新币，Braddell View就能租到。',
])
def test_ceiling_acknowledgement_cannot_hide_wrong_budget_or_offer(reply):
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply),
            with_budget(factual_tools(('needs',)), 1450))


@pytest.mark.parametrize('quote', [
    '请把房查好后把已经知道的和仍需向房东确认的部分分开。',
    '请把房源联系好后把已经知道的和仍需向房东确认的部分分开。',
    '请把筛选出来的房源和仍需向房东确认的部分分开。',
    '请把已经知道的和仍需向房东确认的部分分开后实际查房。',
    '请把已经知道的和仍需向房东确认的部分分开并联系房东。',
])
def test_known_unknown_nominals_cannot_project_away_real_actions(quote):
    assert not valid_response_request_quote(quote, quote, span=(0, len(quote)))


@pytest.mark.parametrize('prefix', ['房东说：', '假设以后有人问：', '不要', '“'])
def test_known_unknown_pair_cannot_escape_original_noncurrent_scope(prefix):
    quote = '请把已经知道的和仍需向房东确认的部分分开'
    message = prefix + quote
    assert not valid_response_request_quote(quote, message, span=(len(prefix), len(message)))

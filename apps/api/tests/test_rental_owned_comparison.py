"""Narrow factual comparison permission is not implicit discovery consent."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.domain.rental_followthrough import existing_source_comparison_requested
from api.services.rental_owned_comparison import comparison_ids

A='有窗更好但不是必须。先按这个软偏好比较刚才的两套，不找新房，不重新算通勤。'
B='独立卫生间更好但不是必须，只比较刚才已经看过的选择，不找新的，也不重新查路线。'


@pytest.mark.parametrize('message',[A,B,'比较刚才的两套，不找新房，不查路线。','保持暂停，只比较刚才的两套，不找新房，不重算路。'])
def test_explicit_owned_no_discovery_and_no_route_permission(message):
    assert existing_source_comparison_requested(message)


@pytest.mark.parametrize('message',[
    '假设比较刚才的两套，不找新房，不重新算通勤。',
    '“比较刚才的两套，不找新房，不重新算通勤”是什么意思？',
    '有人说比较刚才的两套，不找新房，不重新算通勤。',
    '比较刚才的两套，不找新房。',
    '比较刚才的两套，不重新算通勤。',
    '不要比较刚才的两套，不找新房，不重新算通勤。',
    '为什么比较刚才的两套，不找新房，不重新算通勤？',
    '比较刚才的两套，继续找新房，重新算通勤。'])
def test_quote_hypothesis_missing_or_negative_scope_does_not_authorize(message):
    assert not existing_source_comparison_requested(message)


def test_latest_actual_display_group_not_old_catalog_rows_or_previous_different_options():
    old,first,second=uuid4(),uuid4(),uuid4()
    tools=SimpleNamespace(message=A,search_paused=False,context_reset=False,
        historical_listing_ids={old,first,second},baseline_listing_ids=(first,second,old),
        source_consultation_refs=tuple({'listing_id':str(key),'display_sequence':seq}
            for key,seq in ((old,'3'),(first,'5'),(second,'5'))))
    assert comparison_ids(tools)==(first,second)
    tools.message='比较刚才的第三套和第四套，不找新房，不重新算通勤。'
    assert comparison_ids(tools)==()
    tools.message='比较刚才的这套，不找新房，不重新算通勤。'
    assert comparison_ids(tools)==()


def test_unknown_or_single_named_source_does_not_expand_to_displayed_group():
    first,second=uuid4(),uuid4()
    tools=SimpleNamespace(message=A,search_paused=False,context_reset=False,
        historical_listing_ids={first,second},baseline_listing_ids=(first,second),
        source_consultation_refs=({'listing_id':str(first),'title':'Alpha House'},
            {'listing_id':str(second),'title':'Beta House'}))
    for scope in ('刚才的Alpha House和未知房源','刚才的Unseen House和Other House','刚才的这套'):
        tools.message=f'只比较{scope}，不找新房，不重新算通勤。'
        assert comparison_ids(tools)==()
    tools.message='只比较刚才的Alpha House和Beta House，不找新房，不重新算通勤。'
    assert comparison_ids(tools)==(first,second)


def factual_tools(*,budget=900,male=False,unclear_price=False):
    import json
    from pathlib import Path

    from test_advisor_ranking import inventory
    from test_progressive_recommendations import _listing
    from test_rental_constraint_fidelity import preference
    from test_rental_source_consultation import add_read

    from api.domain.preference_identity import state_identity
    from api.domain.preferences import PreferenceState
    from api.domain.rental_candidate_evidence import inspect_candidate
    from api.domain.rental_decision import decision_evidence

    gold=json.loads((Path(__file__).parent/'fixtures/rental_owned_comparison_gold.json').read_text())
    rows=[]
    for raw,amount in zip(gold['rows'],(1300,980),strict=True):
        description=('普通房报价1180，水电另计，周期未说明。' if unclear_price and rows else raw['description'])
        rows.append(_listing(eligibility='needs_confirmation',rent=amount).model_copy(update={**raw,
            'description':description,'advisor_evidence':inspect_candidate(title=raw['title'],
                description=description,listing_type='room',metadata={})}))
    state=PreferenceState(values=(preference('budget.max_monthly_sgd',budget),preference('household.occupants',1)))
    tools=SimpleNamespace(message=A,state=state,original=state,task_id=uuid4(),search_is_partial=True,
        search_paused=False,context_reset=False,search_identity=state_identity(state),search_result=inventory(*rows),
        historical_listing_ids={r.listing_id for r in rows},baseline_listing_ids=tuple(r.listing_id for r in rows),
        observed_listing_ids={r.listing_id for r in rows},sources={},source_listing_ids={},observations={},
        source_consultation_refs=tuple({'listing_id':str(r.listing_id),'title':r.title}for r in rows),
        user_reports=('更正，是帮弟弟找，实际一个男生入住。',)if male else (),notes={},journey=None)
    tools.search_result=tools.search_result.model_copy(update={'projection':SimpleNamespace(catalog_revision='current')})
    tools.decision=lambda row:decision_evidence(row,tools.state,reports=tools.user_reports)
    for row in rows:
        add_read(tools,row)
    return tools,rows


def test_budget_conflicts_are_factual_explanations_not_recommendation_admission():
    from api.services.conversation_agent import bind_execution_evidence, validate_answer
    from api.services.rental_owned_comparison import owned_source_comparison
    from api.services.rental_progressive_gate import personalized_allowed

    tools,rows=factual_tools()
    answer=owned_source_comparison(tools)
    assert answer is not None and not answer.listing_ids and not answer.travel_references
    assert answer.reply.count('不符合你当前的预算上限，不建议选它')==2
    assert not any(personalized_allowed(row,tools)for row in rows)
    validate_answer(bind_execution_evidence(answer,tools),tools)


def test_male_conflict_keeps_current_female_only_source_explanation_not_selection():
    from api.services.rental_owned_comparison import owned_source_comparison
    from api.services.rental_progressive_gate import personalized_allowed

    tools,rows=factual_tools(budget=1477,male=True)
    answer=owned_source_comparison(tools)
    assert answer is not None and not answer.listing_ids
    assert '入住性别要求' in answer.reply and '不建议选它' in answer.reply
    assert not personalized_allowed(rows[0],tools)


def test_unknown_room_party_period_only_retains_raw_text_without_monthly_total_claim():
    from api.services.conversation_agent import validate_answer
    from api.services.rental_owned_comparison import (
        is_canonical_owned_comparison,
        owned_source_comparison,
    )

    tools,_=factual_tools(budget=1477,unclear_price=True)
    answer=owned_source_comparison(tools)
    assert answer is not None and '普通房报价1180' in answer.reply
    assert '报价的房型、人数和周期尚不能确认' in answer.reply
    assert '1180/月' not in answer.reply and not answer.listing_ids
    validate_answer(answer,tools)
    forged=answer.model_copy(update={'reply':answer.reply.replace('报价1180','月租1180/月')})
    assert not is_canonical_owned_comparison(forged,tools)
    with pytest.raises(ValueError):
        validate_answer(forged,tools)


@pytest.mark.parametrize('slots,seconds,expected',[(0,30,0),(1,30,1),(4,.49,0),(4,30,2)])
def test_owned_read_planner_respects_original_count_and_deadline(slots,seconds,expected):
    from api.services.rental_owned_comparison import comparison_calls

    tools,rows=factual_tools()
    tools.sources,tools.source_listing_ids,tools.observations={},{},{}
    calls=comparison_calls(tools,tools_remaining=slots,seconds_remaining=seconds)
    assert len(calls)==expected
    assert {call.listing_id for call in calls} <= {row.listing_id for row in rows}


def test_planner_preserves_pending_actions_and_does_not_repeat_success_or_failure():
    from api.domain.conversation_agent import ReadHome, UpdatePreferences
    from api.services.rental_owned_comparison import comparison_calls

    tools,rows=factual_tools()
    assert not comparison_calls(tools,tools_remaining=4,seconds_remaining=30)
    tools.sources,tools.source_listing_ids,tools.observations={},{},{}
    pref=UpdatePreferences(tool='preferences.propose')
    first=ReadHome(tool='listings.detail',listing_id=rows[0].listing_id)
    second=ReadHome(tool='listings.detail',listing_id=rows[1].listing_id)
    assert not comparison_calls(tools,queued_calls=(pref,first),tools_remaining=2,seconds_remaining=30)
    assert comparison_calls(tools,queued_calls=(pref,first,first),tools_remaining=3,seconds_remaining=30)==(second,)
    assert comparison_calls(tools,attempted_ids=(rows[0].listing_id,),tools_remaining=2,seconds_remaining=30)==(second,)
    assert not comparison_calls(tools,attempted_ids=(rows[0].listing_id,),queued_calls=(second,),
        tools_remaining=1,seconds_remaining=30)


def test_partial_only_quotes_succeeded_current_sources_and_does_not_gain_a_card():
    from api.services.conversation_agent import validate_answer
    from api.services.rental_owned_comparison import (
        comparison_outcome,
        is_canonical_owned_comparison,
    )

    tools,rows=factual_tools()
    first=next(iter(tools.observations))
    del tools.observations[first]
    assert comparison_outcome(tools)is None
    tools.owned_comparison_completion_attempted=True
    partial=comparison_outcome(tools)
    assert partial is not None and not partial.listing_ids and '尚未完成' in partial.reply
    assert rows[0].title not in partial.reply and rows[1].title in partial.reply
    assert is_canonical_owned_comparison(partial,tools)
    validate_answer(partial,tools)
    forged=partial.model_copy(update={'reply':partial.reply+'第一项已经查实1300/月。'})
    assert not is_canonical_owned_comparison(forged,tools)
    with pytest.raises(ValueError):
        validate_answer(forged,tools)


def test_paused_explicit_comparison_is_read_permission_not_a_resume():
    from api.services.rental_owned_comparison import (
        comparison_calls,
        comparison_outcome,
    )

    tools,rows=factual_tools()
    tools.search_paused=True
    tools.message='保持暂停，只比较刚才的两套，不找新房，不重新算通勤。'
    assert comparison_ids(tools)==tuple(row.listing_id for row in rows)
    assert comparison_outcome(tools)is not None and tools.search_paused is True
    tools.sources,tools.source_listing_ids,tools.observations={},{},{}
    assert len(comparison_calls(tools,tools_remaining=3,seconds_remaining=30))==2
    tools.message='保持暂停，不要再做比较。'
    assert not comparison_calls(tools,tools_remaining=3,seconds_remaining=30)
    assert comparison_outcome(tools)is None and tools.search_paused is True


@pytest.mark.parametrize('message', [
    '保持暂停，只比较刚才的两套房间条件和报价，不找新房，不重新算通勤。',
    '保持暂停，只比较刚才的两套，不找新房，不重新算通勤。',
    '先暂停，就刚才两套的独卫情况和房间条件对比一下，原文没有写就逐套说未知，不要查其他房源或重算路线。',
    '保持暂停，只比较刚才的两套房间条件和报价',
    '保持暂停，只比较刚才两套的采光、隔音与尚未识别的属性。',
])
def test_owned_comparison_source_reference_is_independent_of_aspect_vocabulary_and_verb_position(message):
    from api.domain.rental_followthrough import existing_source_comparison_goal
    tools, rows = factual_tools()
    tools.message = message; tools.search_paused = True
    goal = existing_source_comparison_goal(message)
    assert goal and goal.quote in message and goal.reference_text in goal.quote
    assert goal.count_text == '两'
    assert comparison_ids(tools) == tuple(row.listing_id for row in rows)


@pytest.mark.parametrize('message', [
    '广告写着“保持暂停，只比较刚才的两套房间条件和报价”。我只是转述这句，不要执行。',
    '假如以后我说“只比较刚才两套的房间条件和报价”，你会怎么做？现在不要执行，也不要暂停。',
    '不要只比较刚才两套的房间条件和报价；我还想听听后续怎么找，先不要进行新的查询。',
    '我比较过刚才两套的房间条件和报价，不找新房，不重新算通勤。',
])
def test_aspect_comparison_report_hypothesis_negative_exclusivity_and_declaration_grant_no_reads(message):
    from api.services.rental_owned_comparison import (
        comparison_calls,
        comparison_scope_clarification,
    )
    tools, _ = factual_tools(); tools.message = message
    assert not existing_source_comparison_requested(message) and not comparison_ids(tools)
    assert not comparison_calls(tools, tools_remaining=3, seconds_remaining=30)
    assert comparison_scope_clarification(tools) is None


@pytest.mark.parametrize('count', [0, 1, 3])
def test_aspect_comparison_missing_or_ambiguous_pair_clarifies_without_hidden_fallback(count):
    from api.services.rental_owned_comparison import (
        comparison_calls,
        comparison_scope_clarification,
    )
    tools, rows = factual_tools()
    keys = (*[row.listing_id for row in rows], uuid4())[:count]
    tools.message = '保持暂停，只比较刚才两套的房间条件和报价。'
    tools.search_paused = True
    tools.historical_listing_ids = set(keys)
    tools.baseline_listing_ids = keys
    tools.source_consultation_refs = tuple({'listing_id': str(key), 'title': 'Owned'} for key in keys)
    assert existing_source_comparison_requested(tools.message)
    assert not comparison_ids(tools) and not comparison_calls(tools, tools_remaining=3, seconds_remaining=30)
    question = comparison_scope_clarification(tools)
    assert question and question.intent == 'ask' and '未确定' in question.reply
    assert not question.listing_ids and not question.citations


def test_aspect_extra_unproven_source_is_not_swallowed_as_an_attribute_or_arbitrary_third():
    from api.services.rental_owned_comparison import (
        comparison_calls,
        comparison_scope_clarification,
    )
    tools, _ = factual_tools()
    tools.message = '保持暂停，只对比刚才两套的房间条件和报价，再把另外那套也一起放进来；不找新房也不算路线。'
    assert existing_source_comparison_requested(tools.message)
    assert not comparison_ids(tools) and not comparison_calls(tools, tools_remaining=3, seconds_remaining=30)
    assert comparison_scope_clarification(tools) is not None
    tools.unresolved_update_receipt = object()
    assert comparison_scope_clarification(tools) is None  # Never erase a failed edit receipt.


def test_aspect_reference_keeps_latest_role_owner_count_and_reset_fences():
    from api.services.rental_owned_comparison import comparison_scope_clarification
    selected, first, second = uuid4(), uuid4(), uuid4()
    tools = SimpleNamespace(message='保持暂停，只比较上一条没被列为合适推荐的两套的独卫情况。',
        context_reset=False, search_paused=True, historical_listing_ids={selected, first, second},
        baseline_listing_ids=(selected,), source_consultation_refs=tuple(
            {'listing_id': str(key), 'display_sequence': '5', 'latest_turn_sequence': '5',
             'presentation_role': role} for key, role in ((selected, 'selected'), (first, 'disclosed'), (second, 'disclosed'))))
    assert comparison_ids(tools) == (first, second)
    tools.source_consultation_refs = tuple({**ref, 'latest_turn_sequence': '6'} for ref in tools.source_consultation_refs)
    assert not comparison_ids(tools)  # Literal previous answer cannot fall back to earlier frame.
    tools.source_consultation_refs = tuple({**ref, 'latest_turn_sequence': '5'} for ref in tools.source_consultation_refs)
    tools.historical_listing_ids = {selected, first}
    assert not comparison_ids(tools)
    tools.context_reset = True
    assert not comparison_ids(tools) and comparison_scope_clarification(tools) is None

"""Focused same-state composition controls, no SQL or external execution."""
from uuid import uuid4

import pytest
from test_rental_task_lifecycle_v2 import compile, tools_for
from test_task_purpose_v2_binding import proposal

from api.domain.conversation_agent import LookupPlace, UpdatePreferences
from api.domain.rental_progressive import RentalTaskState, bind_task_proposal_v2
from api.services.rental_task_lifecycle import observe_action_proposals


def test_current_validated_changes_do_not_need_redundant_model_goal_label():
    tools = tools_for()
    call = UpdatePreferences(tool='preferences.propose', operations=({'f':'household.occupants',
        'v':1,'s':'hard','q':'一个人住'},))
    tools.prepare_preference_change(call)  # same actual writer validation, no mutation
    tools.task_state = observe_action_proposals(tools.task_state, (call,))
    assert compile(tools).call == call


def test_compound_direct_pause_is_a_bound_control_not_new_execution():
    message = '现在暂停新找房和新路线。给我联系前最要紧的三个问题。'
    raw = proposal('给我联系前最要紧的三个问题', 'factual')
    raw.update(control='pause', control_quote='现在暂停新找房和新路线')
    got = bind_task_proposal_v2(raw, message=message)
    assert got.control == 'pause'


def test_arbitrary_pending_targets_do_not_authorize_unregistered_action():
    from api.domain.rental_update_obligation import UpdateTarget
    tools = tools_for()
    call = UpdatePreferences(tool='preferences.propose', operations=({'f':'household.occupants',
        'v':1,'s':'hard','q':'一个人住'},))
    tools.task_state = tools.task_state.request_update_targets((UpdateTarget(field='household.occupants',action='set'),))
    assert not tools.task_state.authorizes_requirement_action(call)


def test_bound_pause_survives_goal_source_failure_in_same_owned_state():
    from api.domain.rental_progressive import bind_task_control_v2
    from api.services.rental_task_lifecycle import canonical_source_scope
    tools = tools_for()
    message = '先暂停新搜索和路线。核对刚才两套广告。'
    tools.message = message
    tools.source_consultation_refs = ()
    raw = proposal('核对刚才两套广告', 'source_inspection', listing_ids=[str(uuid4())])
    raw.update(control='pause', control_quote='先暂停新搜索和路线')
    control = bind_task_control_v2(raw, message=message)
    owned = {k:getattr(tools.task_state,k) for k in ('owner_id','task_id','message_id','epoch')}
    tools.task_state = tools.task_state.accept_control(control, message=message, owned_context=owned)
    context = bind_task_proposal_v2(raw, message=message)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        canonical_source_scope(tools, context)
    assert tools.task_state.search_paused and not tools.task_state.nodes
    assert tools.task_state.accepted_control == control


@pytest.mark.parametrize('message,quote', [
    ('广告说“暂停新搜索和路线”。', '暂停新搜索和路线'),
    ('假设我说暂停新搜索和路线，系统怎样？', '暂停新搜索和路线'),
    ('不要暂停新搜索和路线。', '暂停新搜索和路线'),
])
def test_reported_hypothetical_denied_compound_control_is_not_authority(message, quote):
    from api.domain.rental_progressive import bind_task_control_v2
    raw = proposal(message, 'factual'); raw.update(control='pause',control_quote=quote)
    with pytest.raises(ValueError, match='CONTROL_NOT_CURRENT_USER_REQUEST'):
        bind_task_control_v2(raw, message=message)


def test_pause_control_is_exact_owned_and_resume_has_no_partial_exception():
    from api.domain.rental_progressive import BoundTaskControlV2
    tools = tools_for(); message = '请继续找房。'
    bound = BoundTaskControlV2(action='resume', quote='请继续找房',span=(0,6))
    owned = {k:getattr(tools.task_state,k) for k in ('owner_id','task_id','message_id','epoch')}
    with pytest.raises(ValueError, match='PARTIAL_RESUME_NOT_AUTHORIZED'):
        tools.task_state.accept_control(bound, message=message, owned_context=owned)
    with pytest.raises(ValueError, match='PURPOSE_CONTEXT_NOT_OWNED'):
        tools.task_state.accept_control(bound.model_copy(update={'action':'pause'}), message=message,
            owned_context={**owned,'task_id':'foreign'})


def test_contact_preparation_is_source_free_and_cannot_transport_listing_authority():
    from pydantic import ValidationError

    from api.domain.rental_progressive import RentalTaskProposalV2
    message = '给我联系前最要紧的三个问题。'
    raw = proposal(message, 'contact_preparation')
    bound = bind_task_proposal_v2(raw, message=message)
    assert bound.goals[0].listing_ids == ()
    tools = tools_for()
    state = tools.task_state.model_copy(update={'purpose':None})
    owned = {k:getattr(state,k)for k in ('owner_id','task_id','message_id','epoch')}
    got = state.accept_purpose(bound,message=message,owned_ids=(),owned_context=owned,source_scope_ids=())
    assert got.purpose.goals[0].kind == 'contact_preparation'
    raw['goals'][0]['listing_ids']=['foreign']
    with pytest.raises(ValidationError):
        RentalTaskProposalV2.model_validate(raw)


def test_reserve_tracks_canonical_vs_authored_finalization_without_deadline_extension():
    from api.services.rental_task_lifecycle import finalization_reserve_seconds
    tools = tools_for()
    assert finalization_reserve_seconds(tools) == 2
    tools.task_protocol = 'rental-task-context-v1'
    assert finalization_reserve_seconds(tools) == 12
    tools.task_protocol = 'rental-task-context-v2'
    factual = tools.task_state.purpose.goals[0].model_copy(update={'kind':'factual'})
    tools.task_state = tools.task_state.model_copy(update={'purpose':tools.task_state.purpose.model_copy(update={'goals':(factual,)})})
    assert finalization_reserve_seconds(tools) == 12


def test_non_authorizing_missing_source_goal_does_not_drop_contact_or_grant_read():
    from api.services.rental_task_lifecycle import goal_scope, reconcile_goal_scope
    tools = tools_for()
    tools.source_consultation_refs = ()
    message = '暂停新搜索和路线。给我三个联系前的问题，再说明刚才两套广告的缺口。'
    tools.message = message
    raw = proposal('给我三个联系前的问题','contact_preparation')
    raw['goals'] += proposal('说明刚才两套广告的缺口','explanation',listing_ids=[str(uuid4())])['goals']
    bound = bind_task_proposal_v2(raw,message=message)
    tools.task_state = tools.task_state.model_copy(update={'purpose':None})
    accepted, scope = reconcile_goal_scope(tools,bound)
    assert [g.kind for g in accepted.goals] == ['contact_preparation']
    assert not scope and len(tools.task_state.unresolved_goal_obligations) == 1
    owned = {k:getattr(tools.task_state,k) for k in ('owner_id','task_id','message_id','epoch')}
    tools.task_state = tools.task_state.accept_purpose(accepted,message=message,owned_ids=(),owned_context=owned,source_scope_ids=())
    assert not goal_scope(tools, {'explanation','source_inspection','owned_comparison'})
    assert tools.task_state.unresolved_goal_obligations
    # Omission does not clear the pending source request.
    tools.task_state = tools.task_state.accept_purpose(accepted,message=message,owned_ids=(),owned_context=owned,source_scope_ids=())
    assert tools.task_state.unresolved_goal_obligations
    # Later acceptance clears only that exact current goal identity.
    source = bound.goals[-1]
    tools.task_state = tools.task_state.accept_purpose(bound,message=message,owned_ids=source.listing_ids,
        owned_context=owned,source_scope_ids=source.listing_ids)
    assert tools.task_state.unresolved_goal_obligations == ()


def test_pending_source_intent_rejects_corrupt_checkpoint_and_v1_upgrade():
    from pydantic import ValidationError

    from api.domain.rental_progressive import UnresolvedTaskGoalObligation
    goal = bind_task_proposal_v2(proposal('读广告','source_inspection',listing_ids=['missing']),message='读广告').goals[0]
    with pytest.raises(ValidationError):
        UnresolvedTaskGoalObligation(goal=goal,missing=('ARBITRARY_ERROR',))
    with pytest.raises(ValidationError):
        UnresolvedTaskGoalObligation.model_validate({'goal':goal.model_dump(),'missing':['TASK.SOURCE_SCOPE_NOT_BOUND'],'permission':True})
    with pytest.raises(ValidationError):
        RentalTaskState(owner_id='owner',task_id='task',run_id='run',message_id='m',epoch=0,base_revision=0,
            unresolved_goal_obligations=(UnresolvedTaskGoalObligation(goal=goal,missing=('TASK.SOURCE_SCOPE_NOT_BOUND',)),))


def release_for_budget(**changes):
    from api.llm.contracts import ModelEndpoint
    from api.llm.releases import ResolvedAgentRelease
    return ResolvedAgentRelease(id=None,label='pure-v2',protocol_version='test',primary=ModelEndpoint(
        provider_type='openai',base_url='http://127.0.0.1:1',model='no-network',api_key='',api_key_env=None,
        capabilities={'chatgpt_plan':True,'json_schema':False,'json_object':True}),fallback=None,
        behavior=changes.get('behavior',{}),policy={},managed=False)


def test_full_schema_first_call_can_fit_and_late_input_is_reserved_before_model():
    import json

    from api.services.conversation_transport import TaskUnderstandingV2
    from api.services.rental_task_lifecycle import model_input_admission
    schema = TaskUnderstandingV2.model_json_schema()
    packet = {'task_protocol':'rental-task-context-v2','response_schema':schema,
        'source_clauses':[{'index':0,'quote':'一个人住，请先问最要紧的信息。'}]}
    messages = [{'role':'system','content':json.dumps(packet,ensure_ascii=False,separators=(',',':'))},
        {'role':'user','content':'一个人住，请先问最要紧的信息。'}]
    budget = model_input_admission(release_for_budget(),messages=messages,response_model=TaskUnderstandingV2,
        schema_name='rental_task_understanding_v2',spent=0,token_limit=40000)
    assert budget['admitted'] and budget['total_planned_bound'] <= 40000
    assert budget['not_exact_token_count'] and not budget['vendor_hard_output_bound']
    assert json.loads(messages[0]['content'])['response_schema'] == schema
    late = model_input_admission(release_for_budget(),messages=messages,response_model=TaskUnderstandingV2,
        schema_name='rental_task_understanding_v2',spent=37214,token_limit=40000)
    assert not late['admitted'] and late['remaining_before_call'] == 2786
    huge = model_input_admission(release_for_budget(behavior={'prompts':{'rental_task_v2':'x'*50000}}),
        messages=messages,response_model=TaskUnderstandingV2,schema_name='v2',spent=0,token_limit=40000)
    assert not huge['admitted'] and huge['input_bound'] > budget['input_bound'] + 40000
    oversized_current = '当前用户原话' * 8000
    oversized_messages = [messages[0], {'role':'user','content':oversized_current}]
    denied = model_input_admission(release_for_budget(),messages=oversized_messages,
        response_model=TaskUnderstandingV2,schema_name='v2',spent=0,token_limit=40000)
    assert not denied['admitted'] and oversized_messages[-1]['content'] == oversized_current


def test_model_reservation_is_same_checkpoint_and_never_resets_actual_usage():
    tools = tools_for()
    state = tools.task_state.model_copy(update={'total_tokens':37214,'token_limit':40000})
    with pytest.raises(ValueError,match='MODEL_INPUT_BUDGET_EXHAUSTED'):
        state.reserve_model(token_reservation=3000)
    assert state.total_tokens == 37214 and state.model_calls == 0
    reserved = state.reserve_model(token_reservation=2700)
    assert reserved.model_inflight and reserved.model_token_reservation == 2700
    assert reserved.total_tokens == 37214 and reserved.model_calls == 1
    restored = RentalTaskState.model_validate_json(reserved.model_dump_json())
    assert restored.model_token_reservation == 2700 and restored.model_inflight
    with pytest.raises(ValueError,match='MODEL_RESERVATION_OUTCOME_UNKNOWN'):
        restored.reserve_model(token_reservation=2700)


def test_accepted_pause_without_purpose_cannot_be_resumed_by_same_message_extension():
    from copy import deepcopy

    from api.domain.rental_progressive import bind_task_control_v2
    tools = tools_for()
    message = '暂停新搜索和路线。继续找房。'
    raw = proposal('继续找房','personal_comparison');raw.update(control='pause',control_quote='暂停新搜索和路线')
    state = tools.task_state.model_copy(update={'purpose':None})
    owned = {k:getattr(state,k)for k in ('owner_id','task_id','message_id','epoch')}
    state = state.accept_control(bind_task_control_v2(raw,message=message),message=message,owned_context=owned)
    paused = deepcopy(state)
    raw.update(control='resume',control_quote='继续找房')
    # Original contradictory raw cannot authorize personal execution even
    # before reducer acceptance. Retain the original personal proposal.
    with pytest.raises(ValueError,match='PURPOSE_NOT_CURRENT_USER_REQUEST'):
        bind_task_proposal_v2(raw,message=message)
    assert state == paused and state.search_paused and state.purpose is None

    needs = deepcopy(raw);needs['goals'][0]['kind'] = 'needs'
    # A kind declaration also cannot bypass the original message's STOP at
    # the control binder. Do not mock provenance or force a bound object.
    with pytest.raises(ValueError,match='CONTROL_NOT_CURRENT_USER_REQUEST'):
        bind_task_proposal_v2(needs,message=message)
    assert state == paused

    # Independent lower-reducer adversarial check: a genuinely bound resume
    # from separate resume-only text is presented under the SAME owned
    # message identity after pause was already accepted. This deliberately
    # models raw/proposal replacement, not a later authorized user turn and
    # not successful binding of the original contradictory message.
    resume_only_message = '继续找房。'
    bound = bind_task_proposal_v2(needs,message=resume_only_message)
    assert bound.control == 'resume' and bound.control_quote == '继续找房'
    assert bound.control_span == (0,len('继续找房'))
    with pytest.raises(ValueError,match='PAUSE_CANNOT_BE_REVOKED_BY_EXTENSION'):
        state.accept_purpose(bound,message=resume_only_message,owned_ids=(),owned_context=owned)
    assert state == paused and state.search_paused and state.purpose is None

def test_typed_place_proposal_is_exact_destination_dependency_not_new_query_authority():
    from test_rental_advice_delivery import fixture
    tools = tools_for();tools.state = fixture()[0].state
    tools.original = tools.state
    original = LookupPlace(tool='places.lookup',query='NUS')
    tools.observations['lookup-original']={'tool':'places.lookup','query':'NUS','status':'succeeded','resolution_status':'unresolved'}
    admitted = LookupPlace(tool='places.lookup',query='NUS',search_queries=('National University of Singapore',))
    tools.task_state = tools.task_state.request_actions((admitted,))
    assert compile(tools).call == admitted
    tools.task_state = tools.task_state.model_copy(update={'proposed_actions':()})
    assert compile(tools).call is None
    wrong = LookupPlace(tool='places.lookup',query='Orchard')
    tools.task_state = tools.task_state.request_actions((wrong,))
    assert compile(tools).call is None
    assert 'TASK.PLACE_NOT_CURRENT_REQUIREMENT' in compile(tools).blockers
    tools.task_state = tools.task_state.model_copy(update={'search_paused':True,'proposed_actions':(admitted.model_dump(mode='json'),)})
    assert compile(tools).call is None
    assert original.query == admitted.query  # alternatives do not replace user's query


def browse_tools(message='先给我看两套广告原文，预算稍后再说。'):
    tools = tools_for()
    tools.message = message
    state = tools.task_state.model_copy(update={'purpose':None})
    raw = proposal(message, 'source_browse', display_count=2)
    context = bind_task_proposal_v2(raw, message=message)
    tools.task_state = state.accept_purpose(context,message=message,owned_ids=(),
        owned_context={k:getattr(state,k)for k in ('owner_id','task_id','message_id','epoch')})
    return tools


def test_typed_source_browse_compiles_without_personal_readiness_but_not_routes():
    from api.domain.conversation_agent import CompareCommutes, SearchHomes
    from api.services.rental_task_lifecycle import admit_call
    tools = browse_tools()
    assert isinstance(compile(tools).call, SearchHomes)
    assert isinstance(admit_call(tools, compile(tools).call), SearchHomes)
    with pytest.raises(ValueError, match='EXECUTION_NOT_AUTHORIZED'):
        admit_call(tools, CompareCommutes(tool='commute.compare',listing_ids=(uuid4(),)))
    tools.task_state = tools.task_state.model_copy(update={'search_paused':True})
    assert compile(tools).call is None
    with pytest.raises(ValueError, match='EXECUTION_NOT_AUTHORIZED'):
        admit_call(tools, SearchHomes(tool='listings.search'))


def test_browse_scope_is_current_observed_search_only_not_history_or_foreign_ids():
    from types import SimpleNamespace

    from api.domain.conversation_agent import ReadHome
    from api.domain.preference_identity import state_identity
    from api.services.rental_progressive_gate import (
        is_source_task,
        source_inspection_ids,
    )
    from api.services.rental_task_lifecycle import admit_call
    tools = browse_tools()
    ids = [uuid4() for _ in range(4)]
    tools.search_result = SimpleNamespace(listings=[SimpleNamespace(listing_id=k)for k in ids[:3]],
        projection=SimpleNamespace(catalog_revision='current'))
    tools.observed_listing_ids = set(ids)
    tools.search_identity = state_identity(tools.state)
    assert is_source_task(tools)
    assert source_inspection_ids(tools) == set(ids[:2])
    assert admit_call(tools,ReadHome(tool='listings.detail',listing_id=ids[0]))
    for key in ids[2:]:
        with pytest.raises(ValueError,match='SOURCE_SCOPE_NOT_AUTHORIZED'):
            admit_call(tools,ReadHome(tool='listings.detail',listing_id=key))
    tools.search_identity='stale'
    assert not source_inspection_ids(tools)


@pytest.mark.parametrize('message,quote',[
    ('广告说“先给我看两套广告”。','先给我看两套广告'),
    ('假设我说先给我看两套广告。','先给我看两套广告'),
    ('不要给我看广告。','给我看广告'),
])
def test_browse_does_not_create_authority_from_report_hypothesis_or_denied_quote(message,quote):
    with pytest.raises(ValueError):
        bind_task_proposal_v2(proposal(quote,'source_browse'),message=message)


def test_model_read_view_bounds_old_ads_but_preserves_latest_question_and_user():
    from api.services.rental_task_lifecycle import bounded_task_dialogue
    latest_user='预算现在是1500，请继续。'
    question='你最常去的学校或工作地点是哪里？'
    dialogue=({'role':'user','content':'旧需求'},
        {'role':'assistant','content':'广告甲'*700+'广告乙'*700+question},
        {'role':'user','content':latest_user})
    original=tuple(dict(item)for item in dialogue)
    view,meta=bounded_task_dialogue(dialogue)
    assert sum(len(m['content'].encode())for m in view)<=2048
    assert view[0]['content'].endswith(question) and view[-1]['content']==latest_user
    assert meta['omitted_messages']==1 and meta['clipped_original_indices']==[1]
    assert meta['original_sha256'] and tuple(dialogue)==original
    assert '\ufffd' not in view[0]['content']


def test_model_state_projection_keeps_canonical_values_and_actual_unverified_notes_not_duplicate_quotes():
    from api.domain.conversation_agent import ContextNote
    from api.domain.preferences import PreferenceState, PreferenceValue
    from api.services.rental_task_lifecycle import task_model_state_view
    tools=tools_for()
    tools.state=PreferenceState(values=(PreferenceValue(field='budget.max_monthly_sgd',value=1500,
        strength='hard',source_message_id='prior',evidence_text='最多1500'),))
    tools.notes={'profile':ContextNote(id='profile',source_message_id='prior',quote='我是马来西亚女生')}
    original=tools.state.model_dump(mode='json')
    view,notes=task_model_state_view(tools)
    assert view['values']==[{'field':'budget.max_monthly_sgd','value':1500,'strength':'hard','importance':'important'}]
    assert notes['items'][0]['quote']=='我是马来西亚女生' and notes['items'][0]['status']=='unverified'
    assert tools.state.model_dump(mode='json')==original and original['values'][0]['evidence_text']=='最多1500'

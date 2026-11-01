"""Bounded compiler/proof controls; no SQL, model or provider."""
import json
from uuid import uuid4

import pytest
from test_task_purpose_v2_binding import proposal

from api.domain.conversation_agent import (
    ConversationContext,
    UpdatePreferences,
)
from api.domain.preferences import PreferenceState
from api.domain.rental_progressive import RentalTaskState, bind_task_proposal_v2
from api.llm.contracts import GenerationResult, GenerationUsage
from api.services.conversation_tools import ConversationTools
from api.services.rental_completion import finalize_task_turn
from api.services.rental_task_lifecycle import (
    next_required_action,
    observe_action_proposals,
    stable_node_id,
    visible_proposal,
)


def tools_for(message='一个人住。请帮我找两个房间。', kind='personal_comparison'):
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='current', user_id='owner', task_id=uuid4(),
        allow_commute=True, task_protocol='rental-task-context-v2')
    state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner',
        task_id=str(tools.task_id), run_id=str(uuid4()), message_id='current', epoch=0, base_revision=0)
    quote = '一个人住' if kind == 'needs' else '请帮我找两个房间'
    context = bind_task_proposal_v2(proposal(quote, kind), message=message)
    tools.task_state = state.accept_purpose(context, message=message, owned_ids=(),
        owned_context={k: getattr(state, k) for k in ('owner_id','task_id','message_id','epoch')})
    return tools


def compile(tools, **changes):
    return next_required_action(tools, **{'tools_remaining':4, 'seconds_remaining':40,
        'tokens_remaining':40000, 'permissions':{'listing:search'}, **changes})


def test_completed_operation_identity_does_not_depend_on_compatible_goal_extension():
    tools = tools_for(kind='needs')
    call = UpdatePreferences(tool='preferences.propose', operations=({'f':'household.occupants',
        'v':1,'s':'hard','q':'一个人住'},))
    params = tools.parameters(call)
    key = stable_node_id(tools, call, params)
    second = bind_task_proposal_v2(proposal('请帮我找两个房间', requested_count=2), message=tools.message)
    tools.task_state = tools.task_state.accept_purpose(second, message=tools.message, owned_ids=(),
        owned_context={k: getattr(tools.task_state,k) for k in ('owner_id','task_id','message_id','epoch')})
    assert stable_node_id(tools, call, params) == key
    tools.task_protocol = 'rental-task-context-v1'
    assert stable_node_id(tools, call, params) != key


def test_actual_typed_changes_are_first_dependency_and_not_invented_from_goal():
    tools = tools_for(kind='needs')
    assert compile(tools).call is None
    call = UpdatePreferences(tool='preferences.propose', operations=({'f':'household.occupants',
        'v':1,'s':'hard','q':'一个人住'},))
    tools.task_state = observe_action_proposals(tools.task_state, (call,))
    assert compile(tools).call == call
    denied = compile(tools, tools_remaining=0)
    assert denied.call is None and 'TASK.TOOL_BUDGET_EXHAUSTED' in denied.blockers


def test_needs_save_is_only_subgoal_completion_not_requested_business_done():
    tools = tools_for(kind='needs')
    call = UpdatePreferences(tool='preferences.propose', operations=({'f':'household.occupants',
        'v':1,'s':'hard','q':'一个人住'},))
    tools.task_state = observe_action_proposals(tools.task_state, (call,))
    tools.parameters(call)
    result = tools.execute(call, session=None, provider=None)
    tools.observations['source-1'] = {'tool':call.tool, **result}
    targets = tools.task_state.update_obligation.unresolved
    tools.task_state = tools.task_state.model_copy(update={'update_obligation':
        tools.task_state.update_obligation.accept(targets, source_message_id='current')})
    answer, state, proof = finalize_task_turn(tools)
    assert proof['status'] == 'needs_saved' and state.completion[0].status == 'delivered'
    assert proof['needs_saved_is_not_requested_business_completion']
    assert not answer.listing_ids


@pytest.mark.parametrize('shape',[None,17,{'bad':'shape'}])
def test_malformed_native_envelope_cannot_hide_original_rejection_in_diagnostic(shape):
    generation = GenerationResult(content=json.dumps({'tool_calls':shape}), model='offline',
        usage=GenerationUsage(total_tokens=7))
    observed = visible_proposal(generation, schema='v2', status='rejected', issues=({'path':'tool_calls','reason':'invalid'},))
    assert observed['available'] and observed['content_sha256']
    assert observed['visible_invalid_tool_calls'] == shape
    assert observed['issues'][0]['reason'] == 'invalid'


def test_proposal_diagnostics_are_bounded_known_visible_args_only():
    value = {'task_context':{'goals':[]}, 'api_key':'do-not-store', 'reasoning':'not a proposal'}
    trace = visible_proposal(GenerationResult(content=json.dumps(value),model='offline',usage=GenerationUsage()),schema='v2',status='rejected')
    assert 'do-not-store' not in json.dumps(trace)
    assert trace['visible_arguments']['api_key'] == '[redacted]'
    assert visible_proposal(None,schema='v2',status='unavailable')['available'] is False
    huge = visible_proposal(GenerationResult(content='x'*16001,model='offline',usage=GenerationUsage()),schema='v2',status='rejected')
    assert huge['truncated'] and 'visible_prefix' not in huge


def test_source_read_identity_binds_disclosed_input_not_its_own_fetched_output():
    from types import SimpleNamespace

    from api.domain.conversation_agent import ReadHome
    tools = tools_for()
    lid, oid = uuid4(), uuid4()
    tools.source_consultation_refs = ({'listing_id': str(lid), 'display_sequence': 1,
        'source_run_id': 'owned-disclosed-run'},)
    read = ReadHome(tool='listings.detail', listing_id=lid)
    key = stable_node_id(tools, read, tools.parameters(read))
    tools.search_result = SimpleNamespace(projection=SimpleNamespace(catalog_revision='new-output'),
        listings=(SimpleNamespace(listing_id=lid, observation_id=oid),))
    assert stable_node_id(tools, read, tools.parameters(read)) == key
    tools.source_consultation_refs = ({'listing_id': str(lid), 'display_sequence': 2,
        'source_run_id': 'different-owned-run'},)
    assert stable_node_id(tools, read, tools.parameters(read)) != key


def test_diagnostic_nested_storage_caps_report_actual_truncation():
    generation = GenerationResult(content=json.dumps({'reply':'x'*2100}), model='offline',usage=GenerationUsage())
    trace = visible_proposal(generation, schema='v2', status='accepted')
    assert trace['truncated'] and trace['truncation_limits'] == ['string']
    assert len(trace['visible_arguments']['reply']) == 2000

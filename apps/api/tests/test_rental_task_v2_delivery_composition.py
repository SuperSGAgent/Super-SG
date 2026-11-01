"""A saved dependency cannot erase a validated conversational obligation."""
from uuid import uuid4

from test_rental_task_lifecycle_v2 import tools_for

from api.domain.conversation_agent import AgentStep, UpdatePreferences
from api.services.rental_completion import blocked_answer, finalize_task_turn
from api.services.rental_task_lifecycle import observe_action_proposals


def staged_needs():
    tools = tools_for(kind="needs")
    call = UpdatePreferences(tool="preferences.propose", operations=({"f": "household.occupants",
        "v": 1, "s": "hard", "q": "一个人住"},))
    tools.task_state = observe_action_proposals(tools.task_state, (call,))
    tools.parameters(call)
    result = tools.execute(call, session=None, provider=None)
    tools.observations["source-1"] = {"tool": call.tool, **result}
    targets = tools.task_state.update_obligation.unresolved
    tools.task_state = tools.task_state.model_copy(update={"update_obligation":
        tools.task_state.update_obligation.accept(targets, source_message_id="current")})
    return tools


def test_staged_requirement_and_material_clarification_both_reach_delivery():
    tools = staged_needs()
    draft = AgentStep(action="answer", intent="ask", reply="你通常去哪个学校或工作地点？房租预算是多少？")
    answer, _, proof = finalize_task_turn(tools, draft)
    assert answer.reply == draft.reply
    assert proof["status"] == "needs_saved"
    assert not answer.listing_ids
    assert next(v for v in tools.state.values if v.field.value == "household.occupants").value == 1


def test_no_search_is_not_evidence_that_listing_leads_were_found():
    tools = tools_for()
    answer = blocked_answer(tools, "RENTAL.SELECTED_COMMUTE_NOT_ATTEMPTED")
    assert "房源线索已经找到" not in answer.reply
    assert "尚未" in answer.reply or "还没有" in answer.reply
    assert not answer.listing_ids and not answer.citations


def test_invalid_draft_does_not_bypass_existing_evidence_validation():
    tools = staged_needs()
    draft = AgentStep(action="answer", reply="这套已确认适合你。", listing_ids=(uuid4(),))
    answer, _, proof = finalize_task_turn(tools, draft)
    assert proof["delivery_rejection"] is not None
    assert not answer.listing_ids
    assert "这套已确认适合你" not in answer.reply
    assert "房源线索已经找到" not in answer.reply


def test_contact_preparation_requires_no_fabricated_listing_or_external_send():
    from test_task_purpose_v2_binding import proposal

    from api.domain.rental_progressive import bind_task_proposal_v2

    tools = tools_for()
    tools.message = '请准备三个问题，询问空房、租期和全部费用。'
    context = bind_task_proposal_v2(proposal(tools.message, 'contact_preparation'), message=tools.message)
    # A different current message's purpose is not carried over as authority.
    fresh = tools.task_state.model_copy(update={'purpose': None})
    tools.task_state = fresh.accept_purpose(context, message=tools.message, owned_ids=(),
        owned_context={key: getattr(fresh, key) for key in ('owner_id','task_id','message_id','epoch')})
    answer, _, proof = finalize_task_turn(tools, author_failed=True)
    assert '目前是否仍可出租' in answer.reply and '最短租期' in answer.reply
    assert '每月总费用' in answer.reply and '没有代你发送消息' in answer.reply
    assert not answer.listing_ids and not answer.citations
    assert proof['goals'][0]['missing'] == []


def test_independent_owned_pause_is_acknowledged_without_inventing_completed_purpose():
    from test_task_purpose_v2_binding import proposal

    from api.domain.rental_progressive import bind_task_control_v2

    tools = tools_for()
    tools.message = '现在暂停新找房和新路线。'
    value = proposal(tools.message, 'needs')
    value.update(control='pause', control_quote=tools.message[:-1])
    bound = bind_task_control_v2(value, message=tools.message)
    fresh = tools.task_state.model_copy(update={'purpose': None})
    tools.task_state = fresh.accept_control(bound, message=tools.message,
        owned_context={key: getattr(fresh, key) for key in ('owner_id','task_id','message_id','epoch')})
    answer, state, proof = finalize_task_turn(tools, author_failed=True)
    assert state.search_paused and '已暂停' in answer.reply
    assert proof['status'] == 'unknown' and proof['independent_pause_applied']
    assert not answer.listing_ids


def test_missing_sources_do_not_erase_independent_contact_preparation_or_become_authorized():
    from test_task_purpose_v2_binding import proposal

    from api.domain.rental_progressive import bind_task_proposal_v2
    from api.services.rental_task_lifecycle import goal_scope

    tools = tools_for()
    tools.message = '请核对刚才两套广告。请准备三个问题，询问空房、租期和全部费用。'
    source = proposal('请核对刚才两套广告', 'owned_comparison', listing_ids=[str(uuid4()), str(uuid4())])
    contact = proposal('请准备三个问题，询问空房、租期和全部费用', 'contact_preparation')
    source_context = bind_task_proposal_v2(source, message=tools.message)
    contact_context = bind_task_proposal_v2(contact, message=tools.message)
    fresh = tools.task_state.model_copy(update={'purpose': None})
    owned = {key: getattr(fresh, key) for key in ('owner_id','task_id','message_id','epoch')}
    tools.task_state = fresh.request_unresolved_source_goals(source_context.goals,
        message=tools.message, owned_context=owned).accept_purpose(contact_context,
            message=tools.message, owned_ids=(), owned_context=owned)
    answer, state, proof = finalize_task_turn(tools, author_failed=True)
    assert '每月总费用' in answer.reply and '暂时不能对它们作具体比较' in answer.reply
    assert not goal_scope(tools, {'owned_comparison'})
    assert not answer.listing_ids and not answer.citations
    assert state.unresolved_goal_obligations and proof['status'] == 'partial'
    assert proof['pending_goal_obligations'][0]['execution_authorized'] is False

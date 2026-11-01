"""Control success and incomplete business work are independent outcomes."""
import pytest
from test_rental_task_lifecycle_v2 import tools_for
from test_task_purpose_v2_binding import proposal

from api.domain.conversation_language import response_language
from api.domain.rental_progressive import bind_task_control_v2
from api.services.rental_completion import finalize_task_turn


def paused_tools(message, quote):
    tools = tools_for()
    tools.message = message
    tools.response_language = response_language((message,))
    value = proposal(message, 'needs')
    value.update(control='pause', control_quote=quote)
    bound = bind_task_control_v2(value, message=message)
    fresh = tools.task_state.model_copy(update={'purpose': None})
    tools.task_state = fresh.accept_control(bound, message=message,
        owned_context={key: getattr(fresh, key)
            for key in ('owner_id', 'task_id', 'message_id', 'epoch')})
    return tools


@pytest.mark.parametrize('author_failed', [False, True])
@pytest.mark.parametrize('message,quote,receipt', [
    ('现在暂停新找房和新路线。', '现在暂停新找房和新路线', '已暂停新的找房搜索和路线查询。'),
    ('我现在明确要求：暂停找房和路线。', '暂停找房和路线', '已暂停新的找房搜索和路线查询。'),
    ('Do not search now.',
     'Do not search now', 'New housing searches and route queries are paused.'),
])
def test_control_only_delivers_success_without_generic_failure_or_clarification(message, quote, receipt, author_failed):
    tools = paused_tools(message, quote)
    before = tools.state.model_dump()
    answer, state, proof = finalize_task_turn(tools, author_failed=author_failed)
    assert answer.reply == receipt
    assert answer.intent == 'advise'
    assert proof['status'] == 'unknown' and proof['independent_pause_applied']
    assert ('model_understanding_available' in proof['missing']) == author_failed
    assert 'accepted_task_purpose' in proof['missing']
    assert state.search_paused and not state.completion and not proof['new_execution']
    assert not answer.listing_ids and not answer.citations
    assert tools.state.model_dump() == before


@pytest.mark.parametrize('author_failed', [False, True])
@pytest.mark.parametrize('message,quote,pending', [
    ('暂停找房和路线。预算改成900，并比较之前两套。', '暂停找房和路线', '若本轮还有其他请求，其完成情况尚未确认'),
    ('Do not search now. Set my budget to 900 and compare the previous two homes.',
     'Do not search now', 'Any other requests in this turn remain unconfirmed'),
])
def test_uncovered_mixed_request_is_not_erased_by_control_success(message, quote, pending, author_failed):
    tools = paused_tools(message, quote)
    answer, state, proof = finalize_task_turn(tools, author_failed=author_failed)
    assert pending in answer.reply
    assert '请说明' not in answer.reply and 'Please clarify' not in answer.reply
    assert '暂时没能处理你的请求' not in answer.reply and 'I could not process this request' not in answer.reply
    assert not tools.state.values and not state.completion and not proof['new_execution']
    assert proof['independent_pause_applied'] and proof['status'] == 'unknown'


def test_inherited_pause_without_current_control_does_not_hide_model_failure():
    tools = tools_for()
    tools.task_state = tools.task_state.model_copy(update={'purpose': None, 'search_paused': True})
    answer, _, proof = finalize_task_turn(tools, author_failed=True)
    assert '暂时没能处理' in answer.reply and not proof['independent_pause_applied']


@pytest.mark.parametrize('author_failed', [False, True])
def test_pause_retains_unbound_source_and_unapplied_requirement_obligations(author_failed):
    from uuid import uuid4

    from api.domain.rental_progressive import bind_task_proposal_v2
    from api.domain.rental_update_obligation import UpdateTarget

    message = '暂停找房和路线。预算改成900，核对刚才两套广告。'
    tools = paused_tools(message, '暂停找房和路线')
    context = bind_task_proposal_v2(proposal('核对刚才两套广告', 'owned_comparison',
        listing_ids=[str(uuid4()), str(uuid4())]), message=message)
    state = tools.task_state
    tools.task_state = state.request_unresolved_source_goals(context.goals, message=message,
        owned_context={key: getattr(state, key)
            for key in ('owner_id', 'task_id', 'message_id', 'epoch')}).request_update_targets(
                (UpdateTarget(field='budget.max_monthly_sgd', action='set'),))
    answer, state, proof = finalize_task_turn(tools, author_failed=author_failed)
    assert '若本轮还有其他请求，其完成情况尚未确认' in answer.reply and '未确认的需求修改不能视为已保存' in answer.reply
    assert '暂时不能对它们作具体比较' in answer.reply
    assert state.update_obligation.unresolved and state.unresolved_goal_obligations
    assert 'unapplied_current_requirement_targets' in proof['missing']
    assert proof['pending_goal_obligations'][0]['execution_authorized'] is False
    assert not tools.state.values and not answer.listing_ids


def test_original_repeated_stop_does_not_invent_another_goal_or_hide_failure_evidence():
    message = '先停下，不要继续搜或查路线，先把这次找房停住。'
    tools = paused_tools(message, '不要继续搜或查路线')
    answer, state, proof = finalize_task_turn(tools, author_failed=True)
    assert answer.reply.startswith('已暂停新的找房搜索和路线查询。')
    assert '若本轮还有其他请求' in answer.reply  # Unknown remainder is conditional, not a new purpose.
    assert '暂时没能处理你的请求' not in answer.reply and '请说明' not in answer.reply
    assert proof['status'] == 'unknown' and 'model_understanding_available' in proof['missing']
    assert not state.completion and not proof['new_execution']

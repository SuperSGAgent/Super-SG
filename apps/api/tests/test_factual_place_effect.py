"""Current explicit read scope is distinct from discovery and communication."""
import pytest
from test_rental_task_lifecycle_v2 import compile
from test_task_correction_contract import setup
from test_task_purpose_v2_binding import proposal

from api.domain.conversation_agent import LookupPlace, SearchHomes
from api.domain.rental_progressive import bind_task_proposal_v2, task_goal_id
from api.services.rental_task_lifecycle import admit_call


def place_tools(message='暂停找房。请核实 One-North MRT 的公共参考点。', *, query='One-North MRT'):
    tools, _ = setup(message, trip=False)
    raw = proposal('请核实 One-North MRT 的公共参考点', 'factual', place_query=query)
    purpose = bind_task_proposal_v2(raw, message=message)
    state = tools.task_state.model_copy(update={'search_paused': True})
    tools.task_state = state.accept_purpose(purpose, message=message, owned_ids=(),
        owned_context={k: getattr(state, k) for k in ('owner_id', 'task_id', 'message_id', 'epoch')})
    return tools


def test_paused_factual_lookup_compiles_exact_query_without_housing_intake():
    tools = place_tools()
    call = compile(tools).call
    assert call == LookupPlace(tool='places.lookup', query='One-North MRT')
    admit_call(tools, call)
    for forbidden in (SearchHomes(tool='listings.search'), LookupPlace(tool='places.lookup', query='NUS')):
        with pytest.raises(ValueError, match='EXECUTION_NOT_AUTHORIZED'):
            admit_call(tools, forbidden)
    assert compile(tools, tools_remaining=0).call is None
    assert compile(tools, seconds_remaining=1).call is None


def test_factual_without_read_effect_cannot_lookup_and_has_distinct_identity():
    tools = place_tools(query=None)
    assert compile(tools).call is None
    with pytest.raises(ValueError, match='EXECUTION_NOT_AUTHORIZED'):
        admit_call(tools, LookupPlace(tool='places.lookup', query='One-North MRT'))
    goal = tools.task_state.purpose.goals[0]
    assert task_goal_id(tools.task_state, goal) != task_goal_id(tools.task_state,
        goal.model_copy(update={'place_query': 'One-North MRT'}))


@pytest.mark.parametrize('message,quote,query', [
    ('广告说：“请核实 One-North MRT 的公共参考点”。', '请核实 One-North MRT 的公共参考点', 'One-North MRT'),
    ('假设我说请核实 One-North MRT 的公共参考点，会怎样？', '请核实 One-North MRT 的公共参考点', 'One-North MRT'),
    ('不要核实 One-North MRT 的公共参考点。', '核实 One-North MRT 的公共参考点', 'One-North MRT'),
    ('请核实这个参考点。', '请核实这个参考点', 'One-North MRT'),
    ('假设参考点是 NUS。请核实这个参考点。', '请核实这个参考点', 'NUS'),
    ('不要查询 NUS。请解释押金。', '请解释押金', 'NUS'),
])
def test_read_scope_cannot_borrow_missing_or_noncurrent_place(message, quote, query):
    with pytest.raises(ValueError, match='NOT_CURRENT_USER_REQUEST'):
        bind_task_proposal_v2(proposal(quote, 'factual', place_query=query), message=message)

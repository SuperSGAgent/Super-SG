"""Accepted alternative goals control coverage, never requirements or authority."""
import pytest
from test_fresh_detail_progression import fixture
from test_task_purpose_v2_binding import proposal

from api.domain.conversation_agent import SearchHomes
from api.domain.rental_progressive import RentalTaskState, bind_task_proposal_v2
from api.services.rental_task_lifecycle import project_task_controls


@pytest.mark.parametrize('message,quote', [
    ('不合适，还有别的选择吗', '还有别的选择吗'),
    ('还有別的房源吗？', '还有別的房源吗'),
    ('请找别的房源。', '请找别的房源'),
    ('这些不合适，请看其他选择。', '请看其他选择'),
])
def test_nominal_alternatives_are_not_negative_imperatives(message, quote):
    bound = bind_task_proposal_v2(proposal(quote), message=message)
    assert bound.goals[0].quote == quote


@pytest.mark.parametrize('message,quote', [
    ('别找别的房源。', '找别的房源'),
    ('不要找别的房源。', '找别的房源'),
    ('朋友说：“还有别的选择吗”。', '还有别的选择吗'),
    ('如果不合适，还有别的选择吗？', '还有别的选择吗'),
    ('昨天我问还有别的选择吗。', '还有别的选择吗'),
])
def test_actual_denial_and_noncurrent_alternatives_stay_rejected(message, quote):
    with pytest.raises(ValueError, match='PURPOSE_NOT_CURRENT_USER_REQUEST'):
        bind_task_proposal_v2(proposal(quote), message=message)


def task_state(message, quote):
    from test_task_purpose_v2_binding import accept, state
    return accept(state(), bind_task_proposal_v2(proposal(quote), message=message), message)


@pytest.mark.parametrize('all_seen', [False, True])
def test_current_accepted_goal_advances_real_details_and_shortlist(all_seen):
    tools, rows, old = fixture(all_seen=all_seen)
    tools.message = '不合适，还有别的选择吗'
    tools.task_state = task_state(tools.message, '还有别的选择吗')
    tools.task_protocol = 'rental-task-context-v2'
    before = tools.state.model_dump()
    project_task_controls(tools)
    assert tools.discovery_advance
    page = tools.search_page(SearchHomes(tool='listings.search'))
    ids = {r['listing_id'] for r in page['listings']}
    assert not ids & {str(r.listing_id) for r in old}
    assert bool(ids) is not all_seen
    assert tools.state.model_dump() == before
    assert tools.search_result.listings == rows
    assert RentalTaskState.model_validate_json(tools.task_state.model_dump_json()).purpose == tools.task_state.purpose


def test_unaccepted_sibling_text_cannot_advance_ordinary_comparison():
    tools, _, _ = fixture()
    tools.message = '朋友说还有别的选择吗。请比较房源。'
    tools.task_state = task_state(tools.message, '请比较房源')
    project_task_controls(tools)
    assert not tools.discovery_advance


@pytest.mark.parametrize('quote', [
    '请把当前已找到的房源和待确认事项展示出来',
    '请查看目前已经展示的广告',
    'Show the listings found so far',
])
def test_cumulative_disclosed_history_is_distinct_from_latest_presentation(quote):
    from types import SimpleNamespace
    from uuid import uuid4

    from api.services.rental_task_lifecycle import canonical_source_scope
    ids = tuple(uuid4() for _ in range(3))
    refs = tuple({'listing_id': str(key), 'display_sequence': str(3 if i == 0 else 4),
        'latest_turn_sequence': '4', 'title': f'Source {i}', 'displayed_name': f'Place {i}'}
        for i, key in enumerate(ids))
    tools = SimpleNamespace(message=quote, task_protocol='rental-task-context-v2',
        context_reset=False, historical_listing_ids=set(ids), source_consultation_refs=refs)
    purpose = bind_task_proposal_v2(proposal(quote, 'source_inspection', listing_ids=list(map(str, ids))), message=quote)
    assert canonical_source_scope(tools, purpose) == set(map(str, ids))
    forged = purpose.model_copy(update={'goals': (purpose.goals[0].model_copy(
        update={'listing_ids': (*map(str, ids[:2]), str(uuid4()))}),)})
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        canonical_source_scope(tools, forged)
    tools.message = '只读上一条回答中当前已找到的房源'
    latest = bind_task_proposal_v2(proposal(tools.message, 'source_inspection',
        listing_ids=list(map(str, ids[1:]))), message=tools.message)
    assert canonical_source_scope(tools, latest) == set(map(str, ids[1:]))


def test_compiler_does_not_spend_remaining_source_slots_on_completed_reads(monkeypatch):
    from types import SimpleNamespace
    from uuid import UUID, uuid4

    from test_source_verification_closure import source_tools

    from api.domain.conversation_agent import ReadHome
    from api.services import rental_task_lifecycle
    from api.services.rental_task_lifecycle import next_required_action
    tools, _ = source_tools()
    ids = tuple(str(uuid4()) for _ in range(3))
    goal = tools.task_state.purpose.goals[0].model_copy(update={
        'kind': 'source_inspection', 'listing_ids': ids})
    tools.task_state = tools.task_state.model_copy(update={'purpose':
        tools.task_state.purpose.model_copy(update={'goals': (goal,)})})
    tools.historical_listing_ids = set(map(UUID, ids))
    tools.source_consultation_refs = ()
    monkeypatch.setattr(rental_task_lifecycle, '_prior_node', lambda t, call, p:
        SimpleNamespace(status='succeeded') if isinstance(call, ReadHome)
        and str(call.listing_id) in ids[:2] else None)
    result = next_required_action(tools, tools_remaining=1, seconds_remaining=30,
        tokens_remaining=30000, permissions={'listing:search', 'commute:query'})
    assert result.call is not None and str(result.call.listing_id) == ids[2]

"""Browsing scope and useful intake survive independently of personal fit."""
from types import SimpleNamespace

import pytest
from test_rental_progressive_contract import state
from test_task_composition_v2 import browse_tools

from api.domain.conversation_agent import AgentStep, SearchHomes
from api.domain.search import ListingSearchResult
from api.services import conversation_tools
from api.services.rental_completion import finalize_task_turn


@pytest.mark.parametrize('strength', ['soft', 'hard'])
def test_source_search_retains_requested_location_without_personal_filters(monkeypatch, strength):
    tools = browse_tools()
    tools.state = state(('location.area', '武吉班让、武吉甘柏', strength, '武吉班让、武吉甘柏'),
        ('budget.max_monthly_sgd', 900, 'hard', '预算900'),
        ('household.occupants', 2, 'hard', '两个人住'),
        ('destination.workplace', 'Orchard', 'hard', '在Orchard工作'))
    accepted_before = tools.state.model_dump()
    captured = {}
    def search(session, request, **kwargs):
        captured.update(request=request, context=kwargs['assessment_context'])
        return ListingSearchResult(rule_set_version='m05-search-v1', total=0, listings=())
    monkeypatch.setattr(conversation_tools, 'search_listings', search)
    monkeypatch.setattr(conversation_tools, 'resolve_owned_locality', lambda *a, **k: None)
    monkeypatch.setattr(tools, 'search_page', lambda *a, **k: {'status': 'succeeded'})
    tools.execute(SearchHomes(tool='listings.search'), session=None, provider=SimpleNamespace())
    request = captured['request']
    locations = request.locations if strength == 'hard' else request.soft_locations
    assert set(locations) == {'武吉班让', '武吉甘柏'}
    assert not request.criteria and not request.destination_anchors
    assert captured['context'].scope == 'source_browse'
    assert tools.state.model_dump() == accepted_before


@pytest.mark.parametrize('paused', [False, True])
def test_failed_browse_keeps_honest_partial_and_only_admissible_intake_question(paused):
    tools = browse_tools()
    tools.task_state = tools.task_state.model_copy(update={'search_paused': paused,
        'execution_blockers': ('TASK.OBSERVATION_RESULT_INVALID',)})
    before = tools.state.model_dump()
    # Untrusted authored promise is not a safe fallback when zero ads succeeded.
    draft = AgentStep(action='answer', intent='preview', reply='已经找到两套适合你的房源，租金都在预算内。')
    answer, _, proof = finalize_task_turn(tools, draft)
    assert proof['status'] == 'partial'
    assert not answer.listing_ids and not answer.citations
    assert '已经找到' not in answer.reply
    assert ('仍待执行' if paused else '尚未完成') in answer.reply
    if paused:
        assert 'execution_suspended' in proof['goals'][0]['missing']
    assert ('预算' in answer.reply) is not paused
    assert tools.state.model_dump() == before


def test_failed_browse_does_not_repeat_already_accepted_core_questions():
    tools = browse_tools()
    tools.state = state(('budget.max_monthly_sgd', 1500, 'hard', '预算1500'),
        ('household.occupants', 1, 'hard', '一个人住'))
    answer, _, proof = finalize_task_turn(tools)
    assert proof['status'] == 'partial'
    assert '预算' not in answer.reply and '几个人' not in answer.reply
    assert not answer.listing_ids and not answer.citations

"""Actual HTTP: hydration timeout retains current validated preference saves."""
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.persistence.models import RentalWorkflowRun, RentalWorkflowToolRun


def test_search_result_hydration_timeout_commits_saved_needs_and_replays_no_work(agent, monkeypatch):  # noqa: F811
    from test_advisor_ranking import inventory
    from test_rental_advice_delivery import fixture

    from api.domain.conversation_agent import SearchHomes
    from api.domain.preference_identity import state_identity
    from api.services import rental_progressive_gate
    from api.services.comparison_deadline import current_deadline, work_checkpoint
    from api.services.conversation_tools import ConversationTools
    qualified_runtime(agent, monkeypatch)
    message = '预算1400。先给我看两套广告原文。'
    context = proposal('预算1400', 'needs')
    context['goals'] += proposal('先给我看两套广告原文', 'source_browse')['goals']
    agent.actions.append({'task_context': context, 'changes': {'budget_ceiling_sgd': 1400,
        'evidence_clauses': {'budget_ceiling_sgd': 0}}, 'reply': ''})
    execute, plan = ConversationTools.execute, rental_progressive_gate.current_plan
    calls, cutoffs = [], []
    def actual(self, call, **kwargs):
        if not isinstance(call, SearchHomes):
            return execute(self, call, **kwargs)
        calls.append(call.tool)
        deadline = current_deadline()
        assert deadline is not None
        cutoffs.append(deadline.expires_at)
        row = fixture()[1]
        self.search_result = inventory(row)
        self.search_identity = state_identity(self.state)
        self.observed_listing_ids.add(row.listing_id)
        return {'status': 'succeeded', 'listings': [{'listing_id': str(row.listing_id)}]}
    def slow(current):
        deadline = current_deadline()
        if current.search_result is not None and deadline is not None:
            assert deadline.expires_at == cutoffs[-1]
            deadline.clock = lambda: deadline.expires_at
            work_checkpoint()
        return plan(current)
    monkeypatch.setattr(ConversationTools, 'execute', actual)
    monkeypatch.setattr(rental_progressive_gate, 'current_plan', slow)
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert current_deadline() is None and calls == ['listings.search']
    assert not body['advisor']['candidate_ids'] and 'TASK_COMPLETE' not in body['advisor']['reason_codes']
    assert next(value['value'] for value in body['preference_state']['values']
        if value['field'] == 'budget.max_monthly_sgd') == 1400
    with agent.factory() as session:
        rows = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id']).order_by(RentalWorkflowToolRun.created_at)))
        assert [(row.tool_name, row.status) for row in rows] == [
            ('preferences.propose', 'succeeded'), ('listings.search', 'failed')]
        assert rows[-1].error_code == 'TOOL.EXECUTION_TIMEOUT'
        assert session.get(RentalWorkflowRun, body['workflow_run_id']).status == 'completed'
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed'] and calls == ['listings.search']


@pytest.mark.parametrize('absolute_expired', [False, True])
def test_returned_comparison_settles_only_inside_unchanged_absolute_cutoff(agent, monkeypatch, absolute_expired):  # noqa: F811
    from test_rental_task_lifecycle_v2_postgres import install_inventory_io

    from api.domain.conversation_agent import CompareCommutes
    from api.services import conversation_commutes
    from api.services.comparison_deadline import ComparisonDeadline, current_deadline
    from api.services.conversation_tools import ConversationTools
    qualified_runtime(agent, monkeypatch)
    rows, calls, _ = install_inventory_io(agent, monkeypatch)
    actual = ConversationTools.execute
    cutoffs, provider_cutoffs = [], []
    check = conversation_commutes.check_candidate_commute
    def provider_check(*args, **kwargs):
        deadline = current_deadline()
        assert isinstance(deadline, ComparisonDeadline)  # Never the terminal-only adapter.
        assert deadline.expires_at == cutoffs[-1]
        assert deadline.work_remaining() < deadline.remaining()
        provider_cutoffs.append(deadline.expires_at)
        return check(*args, **kwargs)
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', provider_check)
    def execute(self, call, **kwargs):
        if isinstance(call, CompareCommutes):
            terminal = current_deadline()
            assert terminal is not None
            cutoffs.append(terminal.expires_at)
        result = actual(self, call, **kwargs)
        if isinstance(call, CompareCommutes):
            terminal.deadline.clock = lambda: terminal.expires_at - (0 if absolute_expired else .5)
        return result
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    message = '一个人住，每月最多1500，我在NUS上学，请帮我找两个房间。'
    agent.actions.append({'task_context': proposal('请帮我找两个房间'),
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1500, 'school': 'NUS'}, 'reply': ''})
    response = post(agent, message)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(cutoffs) == 1 and calls == ['preferences.propose', 'places.lookup', 'listings.search', 'commute.compare']
    assert provider_cutoffs and all(cutoff == cutoffs[0] for cutoff in provider_cutoffs)
    assert current_deadline() is None
    if absolute_expired:
        assert not body['advisor']['candidate_ids']
    else:
        assert set(body['advisor']['candidate_ids']) == {str(row.listing_id) for row in rows}
    assert next(value['value'] for value in body['preference_state']['values']
        if value['field'] == 'budget.max_monthly_sgd') == 1500
    with agent.factory() as session:
        route = session.scalar(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'],
            RentalWorkflowToolRun.tool_name == 'commute.compare'))
        assert route.status == ('failed' if absolute_expired else 'succeeded')
        assert route.error_code == ('TOOL.EXECUTION_TIMEOUT' if absolute_expired else None)

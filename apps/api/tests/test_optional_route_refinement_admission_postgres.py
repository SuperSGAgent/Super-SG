"""Real compiler/reservations/codec/replay with controlled external facts.

The inner route clock is a controlled admission witness, not a latency result.
"""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import (
    install_inventory_io,
    qualified_runtime,
)
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.domain.conversation_agent import CompareCommutes
from api.persistence.models import RentalWorkflowRun, RentalWorkflowToolRun
from api.services import commute_comparison
from api.services.comparison_deadline import current_deadline
from api.services.conversation_tools import ConversationTools


def test_actual_caller_retains_owned_primary_routes_when_optional_pair_cannot_fit(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    rows, calls, measured = install_inventory_io(agent, monkeypatch)
    execute, compare = ConversationTools.execute, commute_comparison.compare_candidates
    admissions = []

    def actual(self, call, **kwargs):
        if isinstance(call, CompareCommutes):
            self.comparison_providers = (SimpleNamespace(timeout_seconds=3), SimpleNamespace(timeout_seconds=3))
        return execute(self, call, **kwargs)

    def limited_window(*args, **kwargs):
        deadline = current_deadline()
        cutoff, clock = deadline.expires_at, deadline.clock
        admissions.append(kwargs['minimum_refinement_work_seconds'])
        kwargs['refine'] = lambda row: pytest.fail('Optional dispatch without its original pair window')
        deadline.clock = lambda: cutoff - 2.5
        try:
            result = compare(*args, **kwargs)
            assert deadline.expires_at == cutoff
            return result
        finally:
            deadline.clock = clock

    monkeypatch.setattr(ConversationTools, 'execute', actual)
    monkeypatch.setattr(commute_comparison, 'compare_candidates', limited_window)
    message = '一个人住，每月最多1500，我在NUS上学，请帮我找两个房间。'
    agent.actions.append({'task_context': proposal('请帮我找两个房间'),
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1500, 'school': 'NUS'}, 'reply': ''})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert admissions == [6]
    ids = {str(row.listing_id) for row in rows}
    assert set(map(str, measured)) == ids and set(body['advisor']['candidate_ids']) == ids
    assert calls == ['preferences.propose', 'places.lookup', 'listings.search', 'commute.compare']
    with agent.factory() as session:
        tool = session.scalar(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'],
            RentalWorkflowToolRun.tool_name == 'commute.compare'))
        assert tool.status == 'succeeded' and tool.error_code is None
        assert tool.result['refinement_stop_reason'] == 'ROUTE.REFINEMENT_WINDOW_INSUFFICIENT'
        assert set(tool.result['coverage']['measured_ids']) == ids
        assert {child['binding']['listing_id'] for child in tool.result['route_observations']} == ids
        assert tool.result['_rental_observation']['owner_id']
        run = session.get(RentalWorkflowRun, body['workflow_run_id'])
        assert run.status == 'completed' and run.lease_owner is None
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert len(admissions) == 1 and len(calls) == 4 and len(agent.calls) == 1

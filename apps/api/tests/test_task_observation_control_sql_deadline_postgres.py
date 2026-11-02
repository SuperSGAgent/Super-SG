"""Real bounded control SQL failure during hydration; no external provider I/O."""
import os
from time import monotonic
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import (
    install_inventory_io,
    qualified_runtime,
)
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.persistence.connection_pool import create_bounded_engine
from api.persistence.models import RentalWorkflowRun, RentalWorkflowToolRun
from api.services import rental_task_lifecycle as lifecycle
from api.services.comparison_deadline import ComparisonStopped, current_deadline
from api.services.workflows import RentalWorkflowService


@pytest.mark.parametrize('owned_timeout', [True, False])
def test_returned_comparison_control_sql_timeout_settles_but_unrelated_db_error_does_not(
    agent, monkeypatch, owned_timeout,  # noqa: F811
):
    qualified_runtime(agent, monkeypatch)
    _, calls, _ = install_inventory_io(agent, monkeypatch)
    message = '一个人住，每月最多1500，我在NUS上学，请帮我找两个房间。'
    agent.actions.append({'task_context': proposal('请帮我找两个房间'),
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1500, 'school': 'NUS'}, 'reply': ''})
    authorize = RentalWorkflowService.authorize_tool

    def tighter_fixture_tool(self, *args, **kwargs):
        tool = authorize(self, *args, **kwargs)
        if tool.tool_name == 'commute.compare' and owned_timeout:
            tool.timeout_ms = 2000  # Tighter test only; production limits unchanged.
        return tool

    monkeypatch.setattr(RentalWorkflowService, 'authorize_tool', tighter_fixture_tool)

    def remaining():
        deadline = current_deadline()
        return deadline.remaining() if deadline else None

    def stopped():
        raise ComparisonStopped('isolated_control_checkout_deadline')

    control_engine = create_bounded_engine(os.environ['TEST_DATABASE_URL'],
        remaining=remaining, stopped=stopped, max_size=1)
    # Warm a connection OUTSIDE any deadline, as in the actual long-lived pool.
    with control_engine.connect() as connection:
        assert connection.scalar(text('SELECT 1')) == 1
    apply = lifecycle.apply_observation
    observed = []

    def hydrate(tools, tool, *, source_id):
        scoped = current_deadline()
        if tool.tool_name != 'commute.compare' or scoped is None:
            return apply(tools, tool, source_id=source_id)
        deadline = scoped.deadline
        original_control = deadline.control

        def control_query():
            assert original_control()
            observed.append(deadline.expires_at)
            if not owned_timeout:
                raise OperationalError('SELECT isolated_control', {},
                    RuntimeError('unrelated_database_unavailable'))
            # This real native socket wait is interrupted by the SAME original
            # deadline used by hydration, not a fake timer or another budget.
            with control_engine.connect() as connection:
                connection.execute(text('SELECT pg_sleep(5)'))
            raise AssertionError('Owned control SQL must not finish its sleep')

        deadline.control = control_query
        try:
            return apply(tools, tool, source_id=source_id)
        finally:
            deadline.control = original_control

    monkeypatch.setattr(lifecycle, 'apply_observation', hydrate)
    mid = uuid4().hex
    started = monotonic()
    try:
        response = post(agent, message, message_id=mid)
        elapsed = monotonic() - started
        assert current_deadline() is None and len(observed) == 1
        assert calls == ['preferences.propose', 'places.lookup', 'listings.search', 'commute.compare']
        if not owned_timeout:
            assert response.status_code == 500, response.text
            assert response.json()['detail']['code'] == 'WORKFLOW.PERSISTENCE_FAILED'
            return
        assert response.status_code == 200, response.text
        assert elapsed < 4
        body = response.json()
        assert not body['advisor']['candidate_ids']
        assert 'TASK_COMPLETE' not in body['advisor']['reason_codes']
        assert next(value['value'] for value in body['preference_state']['values']
            if value['field'] == 'budget.max_monthly_sgd') == 1500
        with agent.factory() as session:
            row = session.scalar(select(RentalWorkflowToolRun).where(
                RentalWorkflowToolRun.run_id == body['workflow_run_id'],
                RentalWorkflowToolRun.tool_name == 'commute.compare'))
            assert row.status == 'failed' and row.error_code == 'TOOL.EXECUTION_TIMEOUT'
            run = session.get(RentalWorkflowRun, body['workflow_run_id'])
            assert run.status == 'completed' and run.tool_calls_used == 4
            assert run.lease_owner is None and run.lease_expires_at is None
        replay = post(agent, message, message_id=mid)
        assert replay.status_code == 200 and replay.json()['replayed']
        assert len(observed) == 1 and len(calls) == 4 and len(agent.calls) == 1
        with control_engine.connect() as connection:
            assert connection.scalar(text('SELECT 1')) == 1
    finally:
        control_engine.dispose()

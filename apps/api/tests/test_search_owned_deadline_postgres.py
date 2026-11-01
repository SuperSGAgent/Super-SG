"""Known read timeout settles while original run/lease live; no late facts or retry."""
from uuid import uuid4

from sqlalchemy import select, text
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import events_for, qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.domain.conversation_agent import SearchHomes
from api.persistence.models import RentalWorkflowToolRun
from api.services.comparison_deadline import current_deadline, work_checkpoint
from api.services.conversation_tools import ConversationTools
from api.services.workflows import RentalWorkflowService


def test_search_timeout_discards_complete_partial_view_and_keeps_valid_needs_for_commit(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    message = '预算1400。先给我看两套广告原文。'
    purpose = proposal('预算1400', 'needs')
    purpose['goals'] += proposal('先给我看两套广告原文', 'source_browse')['goals']
    agent.actions.append({'task_context': purpose, 'changes': {'budget_ceiling_sgd': 1400,
        'evidence_clauses': {'budget_ceiling_sgd': 0}}, 'reply': ''})
    original = ConversationTools.execute
    attempts = []
    def execute(self, call, **kwargs):
        if not isinstance(call, SearchHomes):
            return original(self, call, **kwargs)
        deadline = current_deadline()
        assert deadline is not None and 0 < deadline.remaining() <= 30
        assert int(kwargs['session'].scalar(text("SELECT current_setting('statement_timeout')")).removesuffix('ms')) <= 30000
        attempts.append(call.tool)
        self.search_diagnostics = {'late_unusable_facts': True}
        self.search_locality = 'late_unusable_locality'
        self._late_unusable_attribute = True
        deadline.clock = lambda: deadline.expires_at
        work_checkpoint()
        raise AssertionError('Expired read must not publish its result')
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert current_deadline() is None and attempts == ['listings.search']
    assert body['conversation_agent']['model_calls'] == 1
    assert next(v['value'] for v in body['preference_state']['values'] if v['field'] == 'budget.max_monthly_sgd') == 1400
    assert not body['advisor']['candidate_ids'] and 'TASK_COMPLETE' not in body['advisor']['reason_codes']
    events = events_for(agent, body)
    last = [e.payload['state'] for e in events if e.event_type == 'agent.rental_task_checkpoint'][-1]
    assert next(n for n in last['nodes'] if n['tool'] == 'listings.search')['status'] == 'failed'
    with agent.factory() as session:
        row = session.scalar(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'], RentalWorkflowToolRun.tool_name == 'listings.search'))
        assert row.status == 'failed' and row.error_code == 'TOOL.EXECUTION_TIMEOUT'
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert attempts == ['listings.search']


def test_actual_search_sql_deadline_cancels_statement_and_recovers_session(agent, monkeypatch):  # noqa: F811
    from time import monotonic
    qualified_runtime(agent, monkeypatch)
    message = '预算1400。先给我看两套广告原文。'
    purpose = proposal('预算1400', 'needs')
    purpose['goals'] += proposal('先给我看两套广告原文', 'source_browse')['goals']
    agent.actions.append({'task_context': purpose, 'changes': {'budget_ceiling_sgd': 1400,
        'evidence_clauses': {'budget_ceiling_sgd': 0}}, 'reply': ''})
    authorize = RentalWorkflowService.authorize_tool
    def short_isolated_search(self, *args, **kwargs):
        tool = authorize(self, *args, **kwargs)
        if tool.tool_name == 'listings.search':
            tool.timeout_ms = 1500  # Fixture-only tighter budget; production remains30s.
        return tool
    monkeypatch.setattr(RentalWorkflowService, 'authorize_tool', short_isolated_search)
    original = ConversationTools.execute
    attempts = []
    def execute(self, call, **kwargs):
        if not isinstance(call, SearchHomes):
            return original(self, call, **kwargs)
        assert current_deadline() is not None
        attempts.append(call.tool)
        kwargs['session'].execute(text('SELECT pg_sleep(5)'))
        raise AssertionError('Bounded statement must not complete its five-second sleep')
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    started = monotonic()
    response = post(agent, message)
    elapsed = monotonic() - started
    assert response.status_code == 200, response.text
    assert elapsed < 4 and attempts == ['listings.search'] and current_deadline() is None
    body = response.json()
    assert next(v['value'] for v in body['preference_state']['values'] if v['field'] == 'budget.max_monthly_sgd') == 1400
    with agent.factory() as session:
        assert session.scalar(text('SELECT 1')) == 1
        assert session.scalar(text("SELECT current_setting('statement_timeout')")) == '0'
        row = session.scalar(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'], RentalWorkflowToolRun.tool_name == 'listings.search'))
        assert row.status == 'failed' and row.error_code == 'TOOL.EXECUTION_TIMEOUT'

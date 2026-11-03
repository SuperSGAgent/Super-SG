"""Owned HTTP, current search sources, cold event recovery; no upstream I/O."""
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_dynamic_places import point
from test_rental_advice_delivery import fixture
from test_rental_task_lifecycle_v2_postgres import events_for, qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.domain.rental_decision import decision_evidence
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowRun
from api.services import conversation_commutes, conversation_tools, dynamic_places
from api.services.rental_route_control import load_route_reports
from api.services.search import _projection_metadata
from api.services.search_locality import SearchLocality


def install_sources(monkeypatch):
    _, first, _ = fixture(quote='独享普通房，单人900新币/月，可租一年，房东同住，无独立卫生间，禁止吸烟、宠物和访客。',
        offer_quote='单人900新币/月', amount=900)
    first = first.model_copy(update={'address': 'Jurong East A', 'title': 'Source A'})
    second = first.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(),
        'address': 'Jurong East B', 'title': 'Source B',
        'description': first.description.replace('900', '1100'), 'monthly_rent_sgd': Decimal(1100)})
    rows = (first, second)
    searches, routes = [], []
    monkeypatch.setattr(conversation_tools, 'address_provider', lambda: object())
    monkeypatch.setattr(dynamic_places.OwnedPlaceLookup, 'resolve', lambda self, query:
        point('JURONG EAST MRT').model_copy(update={'query_text': query}))
    monkeypatch.setattr(conversation_tools, 'resolve_owned_locality', lambda *a, **k:
        SearchLocality(anchor='Jurong East MRT', terms=(), reference_address='Jurong East MRT'))
    def search(session, request, **kwargs):
        # Exact source revalidation shares the SQL reader with discovery. Count
        # the actual capability, not the common function name; previously this
        # turn never reached its authorized read because its input was too large.
        selected = kwargs.get('only_listing_ids')
        if selected:
            assert set(selected) <= {row.listing_id for row in rows}
        else:
            searches.append(request)
        projection = _projection_metadata(session)
        context = kwargs['assessment_context']
        current = tuple(row.model_copy(update={'candidate_assessment': decision_evidence(row,
            context.state, reports=context.reports, owner_id=context.owner_id,
            task_id=context.task_id, context_epoch=context.context_epoch,
            catalog_revision=projection.catalog_revision)}) for row in rows
            if not selected or row.listing_id in selected)
        return inventory(*current).model_copy(update={'projection': projection})
    monkeypatch.setattr(conversation_tools, 'search_listings', search)
    def route_spy(*a, **k):
        routes.append(True)
        raise AssertionError('Deferred route provider was invoked')
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', route_spy)
    return rows, searches, routes


@pytest.mark.parametrize('traffic_hold', [None, '先不计算交通', '交通还是先不算', '交通时间这次不用算'])
def test_original_f3_search_comparison_is_provisional_with_zero_route_calls_and_replay(agent, monkeypatch, traffic_hold):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    rows, searches, routes = install_sources(monkeypatch)
    cases = json.loads((Path(__file__).parent / 'fixtures/fresh_current_need_actual_proposals.json').read_text())
    original = next(c for c in cases if c['id'] == 'F3')
    if traffic_hold is not None:
        assert original['message'].count('通勤时间先不计算') == 1
        original = {**original, 'message': original['message'].replace('通勤时间先不计算', traffic_hold)}
    agent.actions.append({'task_context': proposal('请实际查房并比较有证据的候选'),
        'changes': original['initial_changes'], 'reply': ''})
    mid = uuid4().hex
    response = post(agent, original['message'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(searches) == 1 and not routes
    assert '未计算' in body['reply'] and '未核实' in body['reply'], body
    assert set(body['advisor']['candidate_ids']) == {str(r.listing_id) for r in rows}, body
    assert not body['recommendation']['confirmed_matches']
    cards = body['recommendation']['preview']
    assert len(cards) == 2 and all(card['category'] == 'needs_confirmation' for card in cards)
    assert all(row['eligibility'] == 'needs_confirmation' for row in body['recommendation']['search_result']['listings'])
    assert all(card['route_evidence_id'] is None and card['route_queried_at'] is None
               and card['why_suitable'] is None and not card['listing']['match_reasons']
               and not card['listing']['ranking_components']
               and card['listing']['screening']['overall_hard_outcome'] == 'UNKNOWN'
               for card in cards)
    events = events_for(agent, body)
    completion = next(e.payload for e in events if e.event_type == 'agent.task_completion')
    assert completion['status'] != 'delivered'
    with agent.factory() as session:
        reports = load_route_reports(session, user_id=USER_ID, task_id=agent.task, epoch=0)
        assert reports and reports[-1][1] == original['message']
    replay = post(agent, original['message'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(searches) == 1 and not routes
    # A source-only request with a route STOP is not a global search pause and
    # grants no new search/route work; it can reread the already disclosed source.
    source_message = '本轮只读刚才第一套广告原文，暂停路线。'
    source = proposal('只读刚才第一套广告原文', 'source_inspection',
        listing_ids=[body['advisor']['candidate_ids'][0]], original_text=True)
    agent.actions.append({'task_context': source, 'reply': ''})
    source_reply = post(agent, source_message, revision=body['preference_revision'])
    assert source_reply.status_code == 200, source_reply.text
    source_body = source_reply.json()
    source_events = events_for(agent, source_body)
    assert len(searches) == 1 and not routes
    assert [e.payload['tool'] for e in source_events if e.event_type == 'tool.authorized'] == ['listings.detail']
    assert source_body['conversation_agent']['final_answer_valid']
    selected_row = next(row for row in rows if str(row.listing_id) == body['advisor']['candidate_ids'][0])
    assert f'单人{int(selected_row.monthly_rent_sgd)}新币/月' in source_body['reply']
    checkpoint = next(e.payload['state'] for e in reversed(source_events)
                      if e.event_type == 'agent.rental_task_checkpoint')
    assert not checkpoint['search_paused']
    assert any(e.event_type == 'assistance.route_work' for e in source_events)
    assert not any(e.event_type == 'agent.task_control' and e.payload.get('control') == 'pause'
                   for e in source_events)
    # Generic search resumption cannot clear the separately owned route hold.
    later = '请继续找房。'
    from api.domain import rental_route_work
    actual_policy = rental_route_work.route_work_policy
    observed = []
    def observe(tools):
        result = actual_policy(tools)
        observed.append((tools.message, result.deferred))
        return result
    monkeypatch.setattr(rental_route_work, 'route_work_policy', observe)
    turn_only = traffic_hold == '交通时间这次不用算'
    if turn_only:
        # The explicit turn-only hold has expired. Observe permitted attempts
        # with bounded synthetic failure, rather than asserting a durable ban.
        def allowed_route(*args, **kwargs):
            routes.append(kwargs['listing_id'])
            return {'status': 'failed', 'code': 'TEST.CONTROLLED_ROUTE_FAILURE'}
        monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', allowed_route)
    agent.actions.append({'task_context': proposal('请继续找房'), 'reply': ''})
    second = post(agent, later, revision=source_body['preference_revision'])
    assert second.status_code == 200, second.text
    assert bool(routes) is turn_only
    # The intervening source request is also explicitly turn-only (本轮).
    # Neither that request nor a turn-only initial hold persists to this turn.
    assert (later, not turn_only) in observed


def test_pre_final_route_event_survives_without_preference_turn_and_clear_cannot_resume_global_search(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    # The owned request hash/run and the existing event chain are the authority;
    # emulate interruption just after its entry transaction, before finalizer.
    from test_route_work_restriction import policy_tools

    from api.domain.rental_route_work import route_work_policy
    from api.domain.workflows import WorkflowPhase
    from api.services.rental_preferences import request_hash
    from api.services.rental_route_control import prepare_route_control
    from api.services.workflows import RentalWorkflowService
    message = '先不要算通勤。'
    mid = uuid4().hex
    with agent.factory.begin() as session:
        run = RentalWorkflowRun(task_id=agent.task, client_message_id=mid,
            request_hash=request_hash(task_id=agent.task, client_message_id=mid, base_revision=0, message=message),
            expected_preference_revision=0, status='running', phase=WorkflowPhase.VALIDATING,
            max_tool_calls=4, time_budget_ms=40000,
            deadline_at=datetime.now(UTC))
        session.add(run)
        session.flush()
        run_id = run.id
        tools = policy_tools((message,))
        tools.user_id, tools.task_id, tools.message_id = USER_ID, agent.task, mid
        tools.task_state = tools.task_state.model_copy(update={'owner_id': USER_ID,
            'task_id': str(agent.task), 'run_id': str(run.id), 'message_id': mid})
        prepare_route_control(session, RentalWorkflowService(session), run, tools)
    with agent.factory() as session:
        prior = load_route_reports(session, user_id=USER_ID, task_id=agent.task, epoch=0)
        assert prior and prior[-1][1] == message
        assert not load_route_reports(session, user_id='foreign', task_id=agent.task, epoch=0)
        assert not load_route_reports(session, user_id=USER_ID, task_id=agent.task, epoch=1)
    cold = policy_tools((*tuple(m for _, m in prior), '请继续找房。'))
    assert route_work_policy(cold).deferred
    cold = policy_tools((*tuple(m for _, m in prior), '现在可以计算通勤。'), paused=True)
    assert not route_work_policy(cold).deferred and not route_work_policy(cold).work_allowed
    with agent.factory.begin() as session:
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.event_type == 'assistance.route_work', RentalWorkflowEvent.run_id == run_id))
        event.payload = {**event.payload, 'owner_id': 'foreign'}
    with agent.factory() as session:
        # Even an internally consistent forged payload cannot assert DB ownership.
        assert not load_route_reports(session, user_id='foreign', task_id=agent.task, epoch=0)
    with agent.factory.begin() as session:
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.event_type == 'assistance.route_work', RentalWorkflowEvent.run_id == run_id))
        event.payload = {**event.payload, 'owner_id': USER_ID, 'request_hash': 'forged'}
    with agent.factory() as session:
        assert not load_route_reports(session, user_id=USER_ID, task_id=agent.task, epoch=0)


def test_actual_route_clear_keeps_global_search_paused(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    agent.actions.append({'task_context': proposal('一个人住', 'needs'),
                          'changes': {'occupants': 1}, 'reply': ''})
    first = post(agent, '一个人住。先暂停找房。先不要算通勤。')
    assert first.status_code == 200, first.text
    body = first.json()
    checkpoint = next(e.payload['state'] for e in reversed(events_for(agent, body))
                      if e.event_type == 'agent.rental_task_checkpoint')
    assert checkpoint['search_paused']
    agent.actions.append({'task_context': proposal('解除路线暂停', 'factual'),
                          'reply': '路线限制已解除，但找房仍暂停。'})
    clear = post(agent, '解除路线暂停。', revision=body['preference_revision'])
    assert clear.status_code == 200, clear.text
    cb = clear.json()
    clear_events = events_for(agent, cb)
    state = next(e.payload['state'] for e in reversed(clear_events)
                 if e.event_type == 'agent.rental_task_checkpoint')
    assert state['search_paused']
    assert not any(e.event_type == 'assistance.search_mode' and e.payload.get('paused') is False
                   for e in clear_events)
    with agent.factory() as session:
        reports = load_route_reports(session, user_id=USER_ID, task_id=agent.task, epoch=0)
    from test_route_work_restriction import policy_tools

    from api.domain.rental_route_work import route_work_policy
    view = route_work_policy(policy_tools(tuple(message for _, message in reports), paused=True))
    assert not view.deferred and not view.work_allowed

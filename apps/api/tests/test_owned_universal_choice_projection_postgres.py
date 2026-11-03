"""Actual Responses + strict reducer + canonical search + SQL cold/replay."""
import hashlib
import json
import os
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_dynamic_places import point
from test_original_compositional_need_grammar_postgres import (
    actual_responses,
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_owned_universal_choice_projection import ORIGINAL
from test_rental_advice_delivery import fixture
from test_rental_task_lifecycle_v2_postgres import events_for
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.domain.rental_decision import assess_candidate, assessment_input
from api.domain.rental_user_choices import project_user_choices
from api.domain.search import SearchScreening
from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun, UserTask
from api.services import conversation_commutes, conversation_tools, dynamic_places
from api.services.conversation_context import load_conversation_context
from api.services.search import _projection_metadata
from api.services.search_locality import SearchLocality


@pytest.mark.parametrize('clause,outcome', [
    ('我们都不吸烟', 'pass'), ('我们也都不抽烟', 'pass'),
    ('我们都吸烟', 'conflict'), ('我们不都吸烟', 'needs_user'),
])
def test_complete_original_with_signed_quantifier_canonical_smoking_cold_replay(agent, monkeypatch, clause, outcome):  # noqa: F811
    packets = actual_responses(agent, monkeypatch)
    _, first, _ = fixture(quote='独享普通房，两个人住1200新币/月。No smoking.',
        offer_quote='两个人住1200新币/月', amount=1200)
    first = first.model_copy(update={'address': 'Bugis A', 'title': 'Source A',
        'monthly_rent_sgd': Decimal(1200)})
    second = first.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(),
        'address': 'Bugis B', 'title': 'Source B'})
    rows = first, second
    searches, routes, assessed, contexts = [], [], [], []
    monkeypatch.setattr(conversation_tools, 'address_provider', lambda: object())
    monkeypatch.setattr(dynamic_places.OwnedPlaceLookup, 'resolve', lambda self, query:
        point('BUGIS MRT').model_copy(update={'query_text': query}))
    monkeypatch.setattr(conversation_tools, 'resolve_owned_locality', lambda *a, **k:
        SearchLocality(anchor='Bugis MRT', terms=(), reference_address='Bugis MRT'))
    def search(session, request, **kwargs):
        searches.append(request)
        projection = _projection_metadata(session)
        ctx = kwargs['assessment_context'].model_copy(update={'criteria': request.criteria,
            'requested_rental_mode': request.rental_mode, 'catalog_revision': projection.catalog_revision})
        contexts.append(ctx)
        current = []
        for row in rows:
            decision = assess_candidate(assessment_input(row), ctx)
            assessed.append(decision)
            screening = decision.screening_result
            current.append(row.model_copy(update={'candidate_assessment': decision,
                'screening': SearchScreening(**screening.model_dump())}))
        return inventory(*current).model_copy(update={'projection': projection})
    monkeypatch.setattr(conversation_tools, 'search_listings', search)
    def route(*a, **k):
        routes.append(True)
        raise AssertionError('Original actual user explicitly deferred route work')
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', route)
    message = ORIGINAL['complete_user_message'].replace('我们都不吸烟', clause)
    agent.actions.append(ORIGINAL['initial_proposal'])
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    events = events_for(agent, body)
    if evidence := os.environ.get('UNIVERSAL_EVIDENCE_DIR'):
        dest = Path(evidence)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / (clause + '-response.private.json')).write_text(json.dumps(body, ensure_ascii=False, indent=2))
        (dest / (clause + '-events.private.json')).write_text(json.dumps([
            {'type': e.event_type, 'payload': e.payload} for e in events], ensure_ascii=False, indent=2, default=str))
    assert body['conversation_agent']['final_answer_valid'], body
    assert len(agent.calls) == len(packets) == 1
    assert json.loads(packets[0])['input'][-1] == {'role': 'user', 'content': message}
    admitted = next(e.payload for e in events if e.event_type == 'agent.model_input_admitted')
    assert admitted['submitted_sha256'] == hashlib.sha256(packets[0]).hexdigest()
    assert admitted['total_planned_bound'] <= 40000 and admitted['token_limit'] == 40000
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    assert values['budget.max_monthly_sgd'] == 3200 and values['household.occupants'] == 2
    assert searches and not routes and assessed
    assert all(next(c for c in d.conditions if c.topic == 'smoking').outcome == outcome for d in assessed)
    questions = [e.payload for e in events if e.event_type == 'agent.rental_progressive_question']
    # A source-pending row may require source work before any user question.
    # It must never repeat the already answered smoking intake in pass cases.
    assert not any(q['topic'] == 'smoking' for q in questions) or outcome == 'needs_user'
    assert next(e.payload['status'] for e in events if e.event_type == 'agent.task_completion') == 'partial'
    with agent.factory() as session:
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
        reports = tuple(session.scalars(select(RentalPreferenceTurn.user_message).where(
            RentalPreferenceTurn.task_id == agent.task,
            RentalPreferenceTurn.sequence >= cold.epoch_start_turn).order_by(RentalPreferenceTurn.sequence)))
        assert reports == (message,)
        actual = next((f.value for f in project_user_choices(reports) if f.topic == 'smoking'), None)
        assert actual == {'pass': 'no_smoking', 'conflict': 'smokes', 'needs_user': None}[outcome]
        cold_context = contexts[0].model_copy(update={'state': cold.preferences, 'reports': reports})
        for row, original in zip(rows, assessed[:2], strict=True):
            rebuilt = assess_candidate(assessment_input(row), cold_context)
            # Cold proof is rebuilt for the saved current context, never
            # restamped from the earlier search object's linear revision.
            assert rebuilt.assessment_context_identity == cold_context.identity
            assert rebuilt.source_identity == original.source_identity
            assert next(c for c in rebuilt.conditions if c.topic == 'smoking').outcome == outcome
        saved = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
        assert saved.user_message == message and saved.assistant_reply == body['reply']
        assert session.get(UserTask, agent.task).preference_state == body['preference_state']
        tools = list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [t.tool_name for t in tools] == ['preferences.propose', 'places.lookup', 'listings.search']
    before = len(agent.calls), len(packets), len(searches), len(routes), [e.id for e in events]
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and replay.json()['preference_state'] == body['preference_state']
    assert before == (len(agent.calls), len(packets), len(searches), len(routes), [e.id for e in events_for(agent, body)])

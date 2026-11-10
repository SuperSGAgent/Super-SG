"""Actual writer, search assessment, question persistence and cold continuation."""
from uuid import uuid4

import pytest
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_dynamic_places import point
from test_rental_advice_delivery import fixture
from test_rental_task_lifecycle_v2_postgres import events_for, qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.domain.normalization import FieldStatus
from api.domain.rental_decision import assess_candidate, assessment_input
from api.domain.search import SearchScreening
from api.services import conversation_commutes, conversation_tools, dynamic_places
from api.services.search import _projection_metadata
from api.services.search_locality import SearchLocality


def install_rows(client, monkeypatch, *, nearby_restricted=False, restriction=""):
    rows = []
    for i, (bath, utilities) in enumerate(((True, True), (True, False), (False, True), (False, False))):
        _, row, _ = fixture(quote='独享普通房，单人900新币/月。' + restriction + ('No pets.' if nearby_restricted else ''),
            offer_quote='单人900新币/月', amount=900)
        rows.append(row.model_copy(update={'title': f'Independent Home {i}',
            'address': f'Block {100+i} Clementi Avenue',
            'private_bathroom': bath, 'utilities_included': utilities, 'max_occupants': 1,
            'field_statuses': {'max_occupants': FieldStatus.PRESENT, 'private_bathroom': FieldStatus.PRESENT,
                'utilities_included': FieldStatus.PRESENT, 'monthly_rent_sgd': FieldStatus.PRESENT}}))
    if nearby_restricted:
        from api.domain.search import SearchReason
        rows = [r.model_copy(update={'match_reasons': (SearchReason(
            code='DESTINATION_REFERENCE_NEARBY', explanation='Source area reference only'),)}) for r in rows]
    searches, routes = [], []
    monkeypatch.setattr(conversation_tools, 'address_provider', lambda: object())
    monkeypatch.setattr(dynamic_places.OwnedPlaceLookup, 'resolve', lambda self, query:
        point('JURONG EAST MRT').model_copy(update={'query_text': query}))
    monkeypatch.setattr(conversation_tools, 'resolve_owned_locality', lambda *a, **k:
        SearchLocality(anchor='Jurong East MRT', terms=(), reference_address='Jurong East MRT'))
    def search(session, request, **kwargs):
        searches.append(request)
        projection = _projection_metadata(session)
        context = kwargs['assessment_context'].model_copy(update={'criteria': request.criteria,
            'requested_rental_mode': request.rental_mode, 'catalog_revision': projection.catalog_revision})
        current = []
        for row in rows:
            d = assess_candidate(assessment_input(row), context)
            s = d.screening_result
            current.append(row.model_copy(update={'candidate_assessment': d,
                'screening': SearchScreening(listing_id=s.listing_id, observation_id=s.observation_id,
                    rule_set_version=s.rule_set_version, decisions=s.decisions,
                    overall_hard_outcome=s.overall_hard_outcome, soft_summary=s.soft_summary.model_dump(),
                    comparison_scope=s.comparison_scope)}))
        return inventory(*current).model_copy(update={'projection': projection})
    monkeypatch.setattr(conversation_tools, 'search_listings', search)
    def route(*args, **kwargs):
        routes.append(True)
        raise AssertionError('Do not spend routes before preference refinement')
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', route)
    return searches, routes


@pytest.mark.parametrize('native', [False, True])
@pytest.mark.parametrize('blocking', ['none', 'question', 'pause'])
def test_eligible_candidates_refine_then_continue_cold_and_replay(agent, monkeypatch, native, blocking):  # noqa: F811
    qualified_runtime(agent, monkeypatch, native=native)
    searches, routes = install_rows(agent, monkeypatch)
    message = '一个人入住，月租最多1500新币，在 Jurong East MRT 工作，请查房比较。'
    agent.actions.append({'task_context': proposal('请查房比较'),
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1500, 'workplace': 'Jurong East MRT'}, 'reply': ''})
    first = post(agent, message)
    assert first.status_code == 200, first.text
    first = first.json()
    assert '独立卫生间' in first['reply'] and '2套' in first['reply'], first
    assert not first['advisor']['candidate_ids'] and not routes
    assert first['preference_state']['consultation']['last_question_fields'] == ['private_bathroom.required']
    assert any(e.event_type == 'agent.task_completion' and e.payload['status'] == 'partial'
        for e in events_for(agent, first))
    if blocking == 'question':
        from sqlalchemy import select

        from api.persistence.models import RentalWorkflowEvent
        with agent.factory.begin() as session:
            for event in session.scalars(select(RentalWorkflowEvent).where(
                    RentalWorkflowEvent.run_id == first['workflow_run_id'],
                    RentalWorkflowEvent.event_type == 'agent.rental_progressive_question')):
                if event.payload.get('schema') == 'rental-delivered-refinement-question-v1':
                    event.payload = {**event.payload, 'reply_sha256': 'damaged'}
    message = '必须有独立卫生间'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'private_bathroom_required': True}, 'reply': ''})
    if blocking == 'pause':
        message += '，先不要找房'
        agent.actions[-1]['task_context'].update(control='pause', control_quote='先不要找房')
    mid = uuid4().hex
    response = post(agent, message, revision=first['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    second = response.json()
    if blocking != 'none':
        assert len(searches) == 1 and not routes
        return
    assert '水电' in second['reply'] and '独立卫生间' not in second['reply'], second
    assert len(searches) == 2 and not routes
    assert next(v['value'] for v in second['preference_state']['values']
        if v['field'] == 'private_bathroom.required') is True
    before = len(agent.calls), len(searches)
    replay = post(agent, message, revision=first['preference_revision'], message_id=mid).json()
    assert replay['replayed'] and replay['reply'] == second['reply']
    assert before == (len(agent.calls), len(searches))

    message = '必须包含水电，先不要查路线'
    agent.actions.append({'task_context': proposal('必须包含水电', 'needs'),
        'changes': {'utilities_included_required': True}, 'reply': ''})
    third = post(agent, message, revision=second['preference_revision'])
    assert third.status_code == 200, third.text
    third = third.json()
    assert len(searches) == 3 and not routes
    assert len(third['advisor']['candidate_ids']) == 1, third
    assert third['preference_state']['consultation']['last_question_fields'] == []


@pytest.mark.parametrize('native', [False, True])
def test_nearby_pending_sources_clarify_commute_before_tenant_rules(agent, monkeypatch, native):  # noqa: F811
    qualified_runtime(agent, monkeypatch, native=native)
    searches, routes = install_rows(agent, monkeypatch, nearby_restricted=True)
    agent.actions.append({'task_context': proposal('请查房比较'),
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1500, 'school': 'SMU'}, 'reply': ''})
    first = post(agent, '一个人住，预算最多1500新币，我在SMU上学，请查房比较。').json()
    assert first['preference_state']['consultation']['last_question_fields'] == ['commute.mode'], first
    assert not first['advisor']['candidate_ids'] and not routes
    assert '宠物' not in first['reply'] and '步行' in first['reply']
    agent.actions.append({'task_context': proposal('接受公交或地铁', 'needs'),
        'changes': {'commute_mode': 'public_transport'}, 'reply': ''})
    second = post(agent, '接受公交或地铁', revision=first['preference_revision']).json()
    assert second['preference_state']['consultation']['last_question_fields'] == ['commute.max_minutes'], second
    assert len(searches) == 2 and not routes and not second['advisor']['candidate_ids']
    agent.actions.append({'task_context': proposal('通勤最多30分钟', 'needs'),
        'changes': {'commute_limit_minutes': 30.0, 'commute_is_mandatory': True}, 'reply': ''})
    third = post(agent, '通勤最多30分钟', revision=second['preference_revision']).json()
    assert len(searches) == 3
    assert '最多愿意花多少分钟' not in third['reply'], third
    assert '宠物' in third['reply'], third
    assert any(v['field'] == 'commute.max_minutes' and v['value'] == 30
        for v in third['preference_state']['values'])


@pytest.mark.parametrize('native', [False, True])
@pytest.mark.parametrize('pause', [False, True])
def test_source_restriction_answer_resumes_owned_goal_cold(agent, monkeypatch, native, pause):  # noqa: F811
    qualified_runtime(agent, monkeypatch, native=native)
    searches, routes = install_rows(agent, monkeypatch, restriction='No cooking.')
    agent.actions.append({'task_context': proposal('请查房比较'),
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1500, 'workplace': 'Jurong East MRT'}, 'reply': ''})
    first = post(agent, '一个人入住，月租最多1500新币，在 Jurong East MRT 工作，请查房比较。').json()
    assert '做饭' in first['reply'] and not first['advisor']['candidate_ids']
    message = '我不需要做饭'
    action = {'task_context': proposal(message, 'needs'), 'changes': {'cooking_required': False}, 'reply': ''}
    if pause:
        message += '，先不要找房'
        action['task_context'].update(control='pause', control_quote='先不要找房')
    agent.actions.append(action)
    mid = uuid4().hex
    second = post(agent, message, revision=first['preference_revision'], message_id=mid).json()
    assert len(searches) == (1 if pause else 2) and not routes
    if not pause:
        assert '独立卫生间' in second['reply']
        assert second['preference_state']['consultation']['last_question_fields'] == ['private_bathroom.required']
    replay = post(agent, message, revision=first['preference_revision'], message_id=mid).json()
    assert replay['replayed'] and replay['reply'] == second['reply']
    assert len(searches) == (1 if pause else 2)


@pytest.mark.parametrize('native', [False, True])
@pytest.mark.parametrize('pause', [False, True])
def test_declined_sensitive_question_continues_only_owned_unpaused_work(agent, monkeypatch, native, pause):  # noqa: F811
    qualified_runtime(agent, monkeypatch, native=native)
    searches, routes = install_rows(agent, monkeypatch, restriction='Female tenants only.')
    agent.actions.append({'task_context': proposal('请查房比较'),
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1500, 'workplace': 'Jurong East MRT'}, 'reply': ''})
    first = post(agent, '一个人入住，月租最多1500新币，在 Jurong East MRT 工作，请查房比较。').json()
    assert '性别' in first['reply'], first
    message = '我不想透露性别'
    action = {'task_context': proposal(message, 'needs'), 'reply': '理解，你可以不回答。'}
    if pause:
        message = '先不要找房'
        action = {'task_context': {'goals': [], 'control': 'pause', 'control_quote': message}, 'reply': '已暂停。'}
    agent.actions.append(action)
    mid = uuid4().hex
    second = post(agent, message, revision=first['preference_revision'], message_id=mid).json()
    assert len(searches) == (1 if pause else 2), second
    assert not routes
    if not pause:
        assert '性别条款吗' not in second['reply']
        assert any(e.event_type == 'agent.rental_eligibility_answers' and
            e.payload['answers'][0]['status'] == 'declined' for e in events_for(agent, second))
        before = len(searches)
        replay = post(agent, message, revision=first['preference_revision'], message_id=mid).json()
        assert replay['replayed'] and replay['reply'] == second['reply'] and len(searches) == before

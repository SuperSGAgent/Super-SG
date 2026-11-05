"""Actual HTTP pending cards, stored disclosure, cold exact-source reading/replay."""
from dataclasses import replace
from decimal import Decimal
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

from api.domain.normalization import FieldStatus
from api.domain.rental_decision import assess_candidate, assessment_input
from api.domain.search import SearchScreening
from api.persistence.models import RentalWorkflowToolRun
from api.services import conversation_commutes, conversation_tools, dynamic_places
from api.services.search import _projection_metadata
from api.services.search_locality import SearchLocality


def qualified_responses_runtime(client, monkeypatch):
    qualified_runtime(client, monkeypatch)
    # Same full source payload/proposals/limits as the preserved ChatCompletions
    # fixture; use the actual deployed Responses JSON-object envelope only.
    from api.routes import rental_chat
    original_release = rental_chat.resolve_agent_release_plan
    def serving_envelope(*args, **kwargs):
        selected = original_release(*args, **kwargs)
        primary = replace(selected.served.primary, capabilities={
            **selected.served.primary.capabilities, 'chatgpt_plan': True,
            'json_schema': False, 'json_object': True})
        return replace(selected, served=replace(selected.served, primary=primary))
    monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', serving_envelope)


@pytest.mark.parametrize('clarification', [False, True])
@pytest.mark.parametrize('single_owned,omit_ids,denied', [
    (False, False, ''), (True, False, ''), (True, True, ''),
    (True, False, 'odd'), (True, True, 'odd'),
    (True, False, 'grammatical'), (True, True, 'grammatical')])
def test_pending_cards_are_stored_and_cold_source_selector_reads_without_new_search(agent, monkeypatch, single_owned, omit_ids, denied, clarification):  # noqa: F811
    qualified_responses_runtime(agent, monkeypatch)
    _, first, _ = fixture(quote='独享普通房，单人900新币/月；只限一人入住；提供单人床及床架，有冷气和窗户。',
        offer_quote='单人900新币/月', amount=900)
    first = first.model_copy(update={'title': 'Source A', 'address': 'Jurong East A'})
    second = first.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(),
        'title': 'Source B', 'address': 'Jurong East B', 'monthly_rent_sgd': Decimal(1100),
        'description': '独享普通房，单人1100新币/月，有冷气和独立卫生间。'})
    if clarification:
        first = first.model_copy(update={'description': first.description + '不允许宠物。', 'max_occupants': 1, 'field_statuses': {'max_occupants': FieldStatus.PRESENT}})
        second = second.model_copy(update={'description': second.description + '只限一人入住。不允许宠物。', 'max_occupants': 1, 'field_statuses': {'max_occupants': FieldStatus.PRESENT}})
    rows, searches, routes, source_reads = ((first,) if single_owned else (first, second)), [], [], []
    monkeypatch.setattr(conversation_tools, 'address_provider', lambda: object())
    monkeypatch.setattr(dynamic_places.OwnedPlaceLookup, 'resolve', lambda self, query:
        point('JURONG EAST MRT').model_copy(update={'query_text': query}))
    monkeypatch.setattr(conversation_tools, 'resolve_owned_locality', lambda *a, **k:
        SearchLocality(anchor='Jurong East MRT', terms=(), reference_address='Jurong East MRT'))
    def search(session, request, **kwargs):
        subset = kwargs.get('only_listing_ids')
        if subset is None:
            searches.append(request)
        else:
            source_reads.append(tuple(map(str, subset)))
        projection = _projection_metadata(session)
        context = kwargs['assessment_context'].model_copy(update={'criteria': request.criteria,
            'requested_rental_mode': request.rental_mode, 'catalog_revision': projection.catalog_revision})
        current = []
        for row in rows:
            if subset is not None and row.listing_id not in subset:
                continue
            decision = assess_candidate(assessment_input(row), context)
            screening = decision.screening_result
            current.append(row.model_copy(update={'candidate_assessment': decision,
                'screening': SearchScreening(listing_id=screening.listing_id,
                    observation_id=screening.observation_id,
                    rule_set_version=screening.rule_set_version, decisions=screening.decisions,
                    overall_hard_outcome=screening.overall_hard_outcome,
                    soft_summary=screening.soft_summary.model_dump(),
                    comparison_scope=screening.comparison_scope)}))
        current = tuple(current)
        if context.scope == 'personal':
            assert all(row.candidate_assessment.eligibility == 'needs_clarification' for row in current)
            assert all(any((c.topic == 'pets' and c.outcome == 'needs_user') if clarification
                           else (c.field == 'lease.term' and c.outcome == 'needs_source')
                           for c in row.candidate_assessment.conditions) for row in current)
        return inventory(*current).model_copy(update={'projection': projection})
    monkeypatch.setattr(conversation_tools, 'search_listings', search)
    def route(*args, **kwargs):
        routes.append(True)
        raise AssertionError('No route work authorized in this source verification')
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', route)
    message = '实际一个人入住。合租但独享卧室。月租最多2000新币。工作地点是 Jurong East MRT。租期必须一年。请查房比较，先不要查路线。'
    agent.actions.append({'task_context': proposal('请查房比较'), 'changes': {
        'occupants': 1, 'rental_mode': 'shared', 'room_privacy': 'private_room',
        'budget_ceiling_sgd': 2000, 'workplace': 'Jurong East MRT',
        'lease_term': '一年', 'lease_is_mandatory': True}, 'reply': ''})
    if clarification:
        message = message.replace('租期必须一年。', '').replace('但独享卧室', '')
        agent.actions[-1]['changes'].pop('room_privacy')
        agent.actions[-1]['changes'].pop('lease_term')
        agent.actions[-1]['changes'].pop('lease_is_mandatory')
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    events = events_for(agent, body)
    assert len(searches) == 1 and not routes
    if clarification:
        assert '会带宠物吗' in body['reply'] and not body['advisor']['candidate_ids'], body
        assert any(e.event_type == 'agent.rental_progressive_question' for e in events), [e.event_type for e in events]
        assert next(e.payload['status'] for e in events if e.event_type == 'agent.task_completion') == 'partial'
        assert post(agent, message, message_id=mid).json()['replayed']
        assert len(searches) == 1 and not routes
        return  # No disclosed cards: source-selector scenarios below need source-pending previews.
    else:
        assert '租期' in body['reply'] and '不是适合你的推荐' in body['reply'], body
    assert set(body['advisor']['candidate_ids']) == {str(row.listing_id) for row in rows}, body
    recommendation = body['recommendation']
    assert not recommendation['confirmed_matches'] and len(recommendation['preview']) == len(rows)
    assert all(card['category'] == 'needs_confirmation' and card['why_suitable'] is None
               and card['route_evidence_id'] is None for card in recommendation['preview'])
    assert all(row['eligibility'] == 'needs_confirmation' for row in recommendation['search_result']['listings'])
    assert next(e.payload['status'] for e in events if e.event_type == 'agent.task_completion') == 'partial'
    assert post(agent, message, message_id=mid).json()['replayed']
    assert len(searches) == 1 and not routes
    # A fresh HTTP request rebuilds disclosed history from the stored response,
    # rather than borrowing the in-memory projection or minting source authority.
    first_id = body['advisor']['candidate_ids'][0]
    if single_owned:
        from test_partial_owned_and_route_closure import ORIGINAL_F1_QUOTE
        source_message = ORIGINAL_F1_QUOTE + '。给出各房源来源和取舍理由，不要把待核实说成符合。'
        if omit_ids:
            source_message = ORIGINAL_F1_QUOTE + '，分别哪些有证据、哪些没写清楚？给出各房源来源和取舍理由，不要把待核实说成符合。'
            source_proposal = proposal(ORIGINAL_F1_QUOTE, 'owned_comparison')
            source_proposal['goals'].append({'kind': 'explanation', 'actor': 'current_user',
                'quote': '给出各房源来源和取舍理由', 'modality': 'request'})
        else:
            source_proposal = proposal(ORIGINAL_F1_QUOTE, 'owned_comparison', listing_ids=[first_id])
    else:
        source_message = '只读刚才第一套广告原文，不要搜索新房或查路线。'
        source_proposal = proposal('只读刚才第一套广告原文', 'source_inspection',
            listing_ids=[first_id], original_text=True)
    if denied:
        negative_quote = ORIGINAL_F1_QUOTE if denied == 'odd' else '比较本轮实际查到的房源'
        source_message = '不要' + negative_quote
        source_proposal = proposal(negative_quote, 'owned_comparison',
            **({} if omit_ids else {'listing_ids': [first_id]}))
    action = {'task_context': source_proposal, 'reply': ''}
    agent.actions.extend([action] * (16 if denied else 1))
    source_mid = uuid4().hex
    read = post(agent, source_message, revision=body['preference_revision'], message_id=source_mid)
    assert read.status_code == 200, read.text
    rb = read.json()
    read_events = events_for(agent, rb)
    if denied:
        assert not source_reads and len(searches) == 1 and not routes
        assert 'TASK.SOURCE_SCOPE_NOT_BOUND' in rb['conversation_agent']['errors']
        with agent.factory() as session:
            assert not list(session.scalars(select(RentalWorkflowToolRun).where(
                RentalWorkflowToolRun.run_id == rb['workflow_run_id'])))
        replay = post(agent, source_message, revision=body['preference_revision'], message_id=source_mid)
        assert replay.json()['replayed'] and replay.json()['reply'] == rb['reply']
        assert not source_reads and len(searches) == 1 and not routes
        return
    if single_owned:
        assert '还缺另一条已展示来源' in rb['reply'], rb
        assert '只限一人' in rb['reply'] and '单人床' in rb['reply']
        assert '国籍限制尚无单独核实' in rb['reply']
        assert '不能证明独享卧室' in rb['reply']
        assert rb['conversation_agent']['final_answer_valid']
        assert 'TASK.SOURCE_SCOPE_NOT_BOUND' not in rb['conversation_agent']['errors']
        assert next(e.payload['status'] for e in read_events if e.event_type == 'agent.task_completion') == 'partial'
        if omit_ids:
            visible = next(e.payload['visible_arguments'] for e in read_events
                if e.event_type == 'agent.task_visible_proposal')
            assert all(not g.get('listing_ids') for g in visible['task_context']['goals'])
            final = [e.payload['state'] for e in read_events
                if e.event_type == 'agent.rental_task_checkpoint'][-1]
            assert all(g['listing_ids'] == [first_id] for g in final['purpose']['goals'])
    else:
        assert rb['advisor']['candidate_ids'] == [first_id], rb
        assert rb['recommendation']['preview'][0]['satisfied'] == []
        assert rb['recommendation']['binding']['score_version'] == 'advisor-ordinal-v1'
        from api.services.recommendations import RecommendationService
        with agent.factory() as session:
            restored = RecommendationService(session).current(user_id=USER_ID, task_id=agent.task)
            assert restored.binding.context_current
            assert restored.binding.score_version == 'advisor-ordinal-v1'
    assert len(searches) == 1 and not routes
    with agent.factory() as session:
        tools = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == rb['workflow_run_id'])))
    assert [(tool.tool_name, tool.status) for tool in tools] == [('listings.detail', 'succeeded')]
    assert source_reads == [(first_id,)]
    replay = post(agent, source_message, revision=body['preference_revision'], message_id=source_mid)
    assert replay.json()['replayed'] and replay.json()['reply'] == rb['reply']
    assert len(searches) == 1 and not routes


def test_real_owned_auth_failed_route_attempt_keeps_qualified_facts_and_hard_limit(agent, monkeypatch):  # noqa: F811
    from test_route_work_restriction_postgres import install_sources

    from api.domain.preference_identity import state_identity
    qualified_responses_runtime(agent, monkeypatch)
    rows, searches, _ = install_sources(monkeypatch)
    attempts=[]
    def failed_route(*args, **kwargs):
        attempts.append(kwargs['listing_id'])
        row=next(row for row in rows if row.listing_id==kwargs['listing_id'])
        return {'status':'unavailable','reason':'ROUTE.PROVIDER_AUTHENTICATION_FAILED',
            'listing':{'listing_id':str(row.listing_id),'observation_id':str(row.observation_id)},
            'preference_identity':state_identity(kwargs['validated_state'])}
    monkeypatch.setattr(conversation_commutes,'check_candidate_commute',failed_route)
    import json
    from pathlib import Path
    original=next(v for v in json.loads((Path(__file__).parent/'fixtures/fresh_current_need_actual_proposals.json').read_text()) if v['id']=='F3')
    message=original['message'].replace('通勤时间先不计算','通勤最多40分钟')
    changes={**original['initial_changes'],'commute_limit_minutes':40,'commute_is_mandatory':True,
        'evidence_clauses':{**original['initial_changes']['evidence_clauses'],
            'commute_limit_minutes':13,'commute_is_mandatory':13}}
    agent.actions.append({'task_context':proposal('请实际查房并比较有证据的候选'),
        'changes':changes,'reply':''})
    mid=uuid4().hex
    response=post(agent,message,message_id=mid)
    assert response.status_code==200,response.text
    body=response.json();events=events_for(agent,body)
    assert len(searches)==1 and attempts
    assert '认证失败' in body['reply'] and '不是适合你的推荐' in body['reply'],body
    assert '通勤硬要求没有放宽' in body['reply']
    assert set(body['advisor']['candidate_ids'])=={str(row.listing_id)for row in rows}
    assert not body['recommendation']['confirmed_matches']
    assert all(card['category']=='needs_confirmation' and card['why_suitable']is None
        and card['route_evidence_id']is None for card in body['recommendation']['preview'])
    hard=next(v for v in body['preference_state']['values']if v['field']=='commute.max_minutes')
    assert hard['value']==40 and hard['strength']=='hard'
    assert next(e.payload['status']for e in events if e.event_type=='agent.task_completion')=='partial'
    assert any(e.event_type=='tool.succeeded' and e.payload.get('tool')=='commute.compare'for e in events)
    replay=post(agent,message,message_id=mid)
    assert replay.json()['replayed'] and replay.json()['reply']==body['reply']
    assert len(searches)==1 and len(attempts)==1

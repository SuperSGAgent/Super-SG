"""Actual structured owner-month evidence, current scope, and historical fences."""
import json
import os
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_owner_listing_postgres import case as owner_case_fixture
from test_owner_listing_postgres import engine as owner_engine_fixture
from test_owner_listing_postgres import publish, request_for
from test_rental_progressive_contract import state

from api.domain.rental_advisor import AdvisorDecision
from api.domain.rental_decision import (
    ASSESSMENT_POLICY_VERSION,
    CandidateAssessmentContext,
    CanonicalOwnerMonthlySource,
    assessment_is_current,
)
from api.persistence.models import (
    OwnerListingSubmission,
    RentalRecommendationSnapshot,
    UserTask,
)
from api.services.recommendations import RecommendationService
from api.services.rental_search import search_request_for_preferences
from api.services.search import search_listings
from api.services.workflows import RentalWorkflowService

engine = owner_engine_fixture
case = owner_case_fixture


def published(case):
    return publish(case,request_for(case,address=f'{uuid4().hex[:9]} Canonical Road',rental_mode='whole_unit',
        monthly_rent_sgd='2500',max_occupants=2,bedrooms=1,description='Monthly rent per month'))


def accepted():
    return state(('household.occupants',2,'hard','我们两人'),('rental_mode','whole_unit','hard','整租'),
        ('budget.max_monthly_sgd',3000,'hard','最多3000'))


def search(session,case,tid):
    s=accepted();request=search_request_for_preferences(s,infer_legacy_evidence=False)
    return s,request,search_listings(session,request,assessment_context=CandidateAssessmentContext(
        state=s,owner_id=case.owner,task_id=str(tid),criteria=request.criteria,requested_rental_mode=request.rental_mode))


def test_actual_owner_monthly_proof_survives_card_store_current_and_old_policy_stays_noncurrent(case):
    listing=published(case);tid=uuid4();s=accepted()
    with Session(case.engine) as session,session.begin():
        session.add(UserTask(id=tid,user_id=case.owner,task_type='find_home',status='active',title='Canonical positive',
            state={},revision=1,preference_state=s.model_dump(mode='json'),preference_revision=s.revision,conversation_turn_sequence=0))
        session.flush()
        started=RentalWorkflowService(session).start(user_id=case.owner,task_id=tid,client_message_id=uuid4().hex,
            request_hash='a'*64,expected_preference_revision=s.revision,release_id=None,max_tool_calls=4,
            time_budget_ms=40000,lease_owner='bounded-test',lease_seconds=60)
        s,request,result=search(session,case,tid)
        row=next(r for r in result.listings if r.listing_id==listing.listing_id)
        decision=row.candidate_assessment
        assert decision.eligibility=='eligible' and decision.qualified_monthly_price.amount==2500
        assert isinstance(decision.qualified_monthly_price.proofs[0],CanonicalOwnerMonthlySource)
        from api.services.candidate_evaluation import evaluate_task_candidates
        matrix=evaluate_task_candidates(session,owner=case.owner,task_id=tid,expected_revision=s.revision,
            listing_ids=(listing.listing_id,))
        assert next(c for c in matrix[0].criteria if c.criterion=='budget.max_monthly_sgd').result=='pass'
        assert next(c for c in matrix[0].criteria if c.criterion=='household.occupants').result=='pass' 
        assert row.max_occupants==2 and row.two_occupants_allowed is None
        assert 'canonical_owner_monthly_source' not in row.model_dump(mode='json')
        assert assessment_is_current(decision,row), decision.model_dump(mode="json")
        from api.domain.search import SearchListing, restore_server_search_result
        from api.services.rental_task_lifecycle import json_value
        payload=json_value(result)
        with pytest.raises(ValueError,match="SERVER_DERIVED_SEARCH_EVIDENCE_NOT_PUBLIC_INPUT"):
            SearchListing.model_validate(json_value(row))
        decoded=restore_server_search_result(payload,owner_id=case.owner,task_id=str(tid))
        assert decoded.listings[0].canonical_owner_monthly_source==row.canonical_owner_monthly_source
        assert assessment_is_current(decoded.listings[0].candidate_assessment,decoded.listings[0],s)
        corrupted=deepcopy(payload);corrupted['listings'][0]['canonical_owner_monthly_source']['amount']='1'
        with pytest.raises(ValueError,match="SERVER_SEARCH_EVIDENCE_IDENTITY_MISMATCH"):
            restore_server_search_result(corrupted,owner_id=case.owner,task_id=str(tid))
        with pytest.raises(ValueError,match="SERVER_SEARCH_EVIDENCE_CONTEXT_MISMATCH"):
            restore_server_search_result(payload,owner_id='foreign',task_id=str(tid))
        card=RecommendationService._candidate(row,None,decision=decision)
        assert any('预算' in text and ('相符' in text or '范围内' in text) for text in card.satisfied), card.model_dump(mode='json')
        advisor=AdvisorDecision(action='preview',candidate_ids=(str(row.listing_id),),preference_revision=s.revision,summary='实际整租月租')
        experience=RecommendationService(session).build_and_store(user_id=case.owner,task_id=tid,workflow_run_id=started.run.id,
            state=s,search_request=request,search_result=result,advisor=advisor)
        assert experience.binding.assessment_policy_version==ASSESSMENT_POLICY_VERSION
        RentalWorkflowService(session).append_event(started.run,'independent.candidate_source_checkpoint',payload)
        run_id=started.run.id
        schema=session.connection().exec_driver_sql('select current_schema()').scalar_one()
    env={**os.environ,'CANDIDATE_EVIDENCE_RESTORE_CASE':json.dumps({'schema':schema,'run_id':str(run_id),
        'owner':case.owner,'task_id':str(tid)})}
    process=subprocess.run([sys.executable,str(Path(__file__).with_name('candidate_evidence_restore_process_worker.py'))],
        env=env,capture_output=True,text=True,timeout=15,check=False)
    assert process.returncode==0,process.stdout+process.stderr
    assert json.loads(process.stdout)=={'source_current':True,'amount':'2500','model_calls':0,'tool_execution':0}
    with Session(case.engine) as session:
        current=RecommendationService(session).current(user_id=case.owner,task_id=tid)
        assert current.binding.context_current
        stored=session.scalar(select(RentalRecommendationSnapshot).where(RentalRecommendationSnapshot.task_id==tid))
        original=deepcopy(stored.response_payload)
        for old in ('rental-candidate-assessment-v1','rental-candidate-assessment-v2','rental-candidate-assessment-v3'):
            payload=deepcopy(original);payload['binding']['assessment_policy_version']=old;stored.response_payload=payload;session.flush()
            before=deepcopy(stored.response_payload)
            assert not RecommendationService(session).current(user_id=case.owner,task_id=tid).binding.context_current
            assert stored.response_payload==before
        session.rollback()


@pytest.mark.parametrize('fault',['no_created_receipt','foreign_owner','projection_period_drift'])
def test_raw_normalized_price_without_actual_coherent_owner_evidence_is_not_current_fit(case,fault):
    listing=published(case)
    with Session(case.engine) as session,session.begin():
        receipt=session.scalar(select(OwnerListingSubmission).where(OwnerListingSubmission.listing_id==listing.listing_id))
        if fault=='no_created_receipt':receipt.outcome='duplicate'
        elif fault=='foreign_owner':receipt.owner_user_id='foreign-owner'
        else:
            from api.persistence.models import ListingSearchDocument
            document=session.scalar(select(ListingSearchDocument).where(ListingSearchDocument.listing_id==listing.listing_id))
            statuses=deepcopy(document.field_statuses)
            statuses['monthly_rent_sgd']['rule_id']='unproven-period'
            document.field_statuses=statuses
        session.flush()
        _s,_,result=search(session,case,uuid4())
        row=next(r for r in result.listings if r.listing_id==listing.listing_id)
        assert row.canonical_owner_monthly_source is None
        assert row.candidate_assessment.qualified_monthly_price is None
        assert row.candidate_assessment.eligibility=='needs_clarification'
        card=RecommendationService._candidate(row,None,decision=row.candidate_assessment)
        assert not any('预算' in text and ('相符' in text or '范围内' in text) for text in card.satisfied)


def test_unowned_expiryless_route_calculation_cannot_be_stored_as_personal_current_route(case):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from api.commute.advisor_evaluation import apply_route_evidence
    from api.domain.rental_decision import assess_candidate, assessment_input
    from api.domain.search import SearchScreening

    listing = published(case)
    tid = uuid4()
    s = state(('household.occupants', 2, 'hard', '我们两人'),
        ('rental_mode', 'whole_unit', 'hard', '整租'),
        ('budget.max_monthly_sgd', 3000, 'hard', '最多3000'),
        ('commute.max_minutes', 30, 'hard', '必须30分钟以内'))
    request = search_request_for_preferences(s, infer_legacy_evidence=False)
    with Session(case.engine) as session, session.begin():
        session.add(UserTask(id=tid, user_id=case.owner, task_type='find_home', status='active', title='Route scope fence',
            state={}, revision=1, preference_state=s.model_dump(mode='json'), preference_revision=s.revision,
            conversation_turn_sequence=0))
        session.flush()
        started = RentalWorkflowService(session).start(user_id=case.owner, task_id=tid, client_message_id=uuid4().hex,
            request_hash='b'*64, expected_preference_revision=s.revision, release_id=None, max_tool_calls=4,
            time_budget_ms=40000, lease_owner='bounded-test', lease_seconds=60)
        result = search_listings(session, request, assessment_context=CandidateAssessmentContext(
            state=s, criteria=request.criteria, requested_rental_mode=request.rental_mode))
        row = next(r for r in result.listings if r.listing_id == listing.listing_id)
        context = row.candidate_assessment.assessment_context
        assert context.owner_id is None and context.task_id is None
        assert context.catalog_revision == result.projection.catalog_revision
        # Matching actual catalog prevents a catalog-conflict rejection from
        # masking the missing route ownership/expiry boundary being exercised.
        unowned = assess_candidate(assessment_input(row), context)
        row = row.model_copy(update={'candidate_assessment': unowned,
            'screening': SearchScreening(**unowned.screening_result.model_dump())})
        result = result.model_copy(update={'listings': (row,), 'total': 1})
        route = SimpleNamespace(id=uuid4(), listing_id=row.listing_id, user_id=None, task_id=None,
            preference_revision=s.revision, status='available', total_seconds=600, stale=False,
            evidence={}, cache_key='b'*64, mode='transit', time_semantics='depart_at',
            travel_at=datetime.now(UTC), timezone='Asia/Singapore', destination_id=uuid4(),
            origin_geo_fact_id=uuid4(), max_walk_distance_m=800, max_transfers=3)
        calculated = apply_route_evidence(s, result, {row.listing_id: route})
        derived = calculated.listings[0]
        assert derived.advisor_group == 'primary'
        assert derived.advisor_evaluation.comparison_scope == 'source_filter'
        assert derived.validated_route_evidence.expires_at is None
        advisor = AdvisorDecision(action='preview', candidate_ids=(str(row.listing_id),),
            preference_revision=s.revision, summary='不能把无归属参考路线当当前个人路线')
        service = RecommendationService(session)
        experience = service.build_and_store(user_id=case.owner, task_id=tid, workflow_run_id=started.run.id,
            state=s, search_request=request, search_result=calculated, advisor=advisor)
        rebound = service._decisions(calculated.listings, s, None, owner_id=case.owner, task_id=tid,
            catalog_revision=result.projection.catalog_revision)[str(row.listing_id)]
        assert rebound.qualified_monthly_price.amount == 2500  # source price is not blanket-banned
        assert next(c for c in rebound.candidate_evaluation.criteria if c.criterion == 'commute.max_minutes').result == 'unknown'
        assert not experience.binding.route_evidence_revisions
        current = service.current(user_id=case.owner, task_id=tid)
        assert not current.binding.route_evidence_revisions
        assert not current.confirmed_matches
        assert all(next(c for c in candidate.listing.advisor_evaluation.criteria if c.criterion == 'commute.max_minutes').result == 'unknown'
            for candidate in current.preview)
        payload = current.model_dump(mode='json')
        assert '通勤条件比较通过' not in str(payload)
        assert '已验证同一出发场景' not in str(payload)

"""SPEC095 actual PG: source cache -> single assessment -> search/card/store/current."""
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_rental_price_evidence import household
from test_rental_source_party_binding_v9b_postgres import (  # noqa: F401
    OLD,
    postgres_engine,
)
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.config import settings
from api.domain.rental_decision import (
    ASSESSMENT_POLICY_VERSION,
    CandidateAssessmentContext,
    decision_evidence,
)
from api.domain.search import ListingSearchRequest
from api.persistence.models import (
    Listing,
    ListingEvidenceProjection,
    ListingObservation,
    ListingSearchDocument,
    ListingSource,
    Property,
    RentalRecommendationSnapshot,
    RentalWorkflowRun,
    Unit,
    UserTask,
)
from api.services import evidence_projection as ep
from api.services.recommendations import RecommendationService
from api.services.search import (
    _projection_metadata,
    rebuild_search_projection,
    search_listings,
)


@pytest.mark.parametrize('raw,amount,party,expected',[
    ('三个人住1800一个月，单人价格请询问。',1800,1,False),
    ('3人住1800一个月，单人价格请询问。',1800,1,False),
    ('两个人住1200一个月。',1200,1,False),
    ('一个人住900一个月。',900,1,True),
    ('两个人住1200一个月。',1200,2,True),
    ('普通房1300/月。',1300,1,True),
])
def test_actual_source_cache_search_card_persist_current_authority_agree(agent,raw,amount,party,expected):  # noqa: F811
    state=household(party)
    state=state.model_copy(update={'values':tuple(p.model_copy(update={'value':2200,'evidence_text':'预算2200'})
        if p.field.value=='budget.max_monthly_sgd' else p for p in state.values)})
    with agent.factory.begin() as session:
        source=ListingSource(id=uuid4(),source_type='manual',name='SPEC095 independent raw relation')
        session.add(source);session.flush()
        row=Listing(source_id=source.id,external_listing_id=str(uuid4()),listing_type='room',status='active',
            publication_status='published',published_at=datetime.now(UTC),
            unit=Unit(property=Property(name='Boon Keng',address='Boon Keng',property_type='hdb_block')),
            observations=[ListingObservation(observed_at=datetime.fromisoformat(OLD['input']['observed_at']),title='普通房',
                description=raw,asking_rent=amount,currency='SGD',max_occupants=2,
                source_provenance='approved',normalization_rule_set_version='spec-002-v1',normalization_metadata={'fields':{}})])
        session.add(row);session.flush();rebuild_search_projection(session)
        doc=session.get(ListingSearchDocument,row.id);assert doc.description==raw
        cache=session.get(ListingEvidenceProjection,doc.observation_id)
        if cache is not None:session.delete(cache);session.flush()
        task=session.get(UserTask,agent.task);task.preference_state=state.model_dump(mode='json');task.preference_revision=state.revision
        catalog=_projection_metadata(session).catalog_revision
        ctx=CandidateAssessmentContext(state=state,owner_id=str(USER_ID),task_id=str(agent.task),catalog_revision=catalog)
        request=ListingSearchRequest(advisor_policy=True,rental_mode='shared',limit=100,criteria=(
            {'criterion_id':'preference:budget.max_monthly_sgd','kind':'HARD','type':'maximum_monthly_rent_sgd','target':2200},))
        phases=['cold','hot']
        if raw==OLD['input']['description']:phases.append('actual_old_stale')
        for phase in phases:
            if phase=='hot':ep.precompute(session,row.id);session.expire_all()
            if phase=='actual_old_stale':
                cache=session.get(ListingEvidenceProjection,doc.observation_id);cache.parser_version=OLD['old_parser_version']
                value=ep.inputs(doc,session.get(ListingObservation,doc.observation_id))
                assert value['description']==OLD['input']['description']
                cache.input_sha256=ep.digest(value);cache.payload=deepcopy(OLD['payload']);session.flush()
            session.info['evidence_projection_stats']={'hits':0,'misses':0}
            result=search_listings(session,request,only_listing_ids=(row.id,),assessment_context=ctx)
            found=result.listings[0];assert found.listing_id==row.id
            assert session.info['evidence_projection_stats']==({'hits':1,'misses':0} if phase=='hot' else {'hits':0,'misses':1})
            budget=next(d for d in found.screening.decisions if d.type=='maximum_monthly_rent_sgd')
            assert budget.status.value==('HARD_PASS' if expected else 'UNKNOWN')
            assert found.screening.comparison_scope=='current_party' and budget.evidence.authority=='current_party'
            decision=decision_evidence(found,state,catalog_revision=catalog,owner_id=USER_ID,task_id=agent.task)
            assert (decision.qualified_monthly_price is not None) is expected
            for supplied in (decision,None):
                card=RecommendationService._candidate(found,None,decision=supplied)
                assert bool([s for s in card.satisfied if '预算' in s and '范围内' in s]) is expected
            from api.services.candidate_evaluation import evaluate_task_candidates
            matrix=evaluate_task_candidates(session,owner=USER_ID,task_id=agent.task,expected_revision=state.revision,listing_ids=(row.id,))
            priced=next(c for c in matrix[0].criteria if c.criterion.value=='budget.max_monthly_sgd')
            assert priced.result==('pass' if expected else 'unknown')
            if phase=='actual_old_stale':
                session.refresh(cache);assert cache.parser_version==OLD['old_parser_version'] and cache.payload==OLD['payload']
        run=RentalWorkflowRun(task_id=agent.task,client_message_id=uuid4().hex,request_hash='a'*64,
            expected_preference_revision=state.revision,status='completed',phase='completed',max_tool_calls=4,
            time_budget_ms=settings.WORKFLOW_TIME_BUDGET_MS,deadline_at=datetime.now(UTC)+timedelta(milliseconds=settings.WORKFLOW_TIME_BUDGET_MS))
        session.add(run);session.flush()
        service=RecommendationService(session)
        experience=service.build_and_store(user_id=USER_ID,task_id=agent.task,workflow_run_id=run.id,state=state,
            search_request=request,search_result=result)
        payload=experience.json_payload()
        assert payload['binding']['assessment_policy_version']==ASSESSMENT_POLICY_VERSION
        def all_keys(value):
            if isinstance(value,dict):
                return set(value).union(*(all_keys(v) for v in value.values()))
            if isinstance(value,list):
                return set().union(*(all_keys(v) for v in value))
            return set()
        assert 'candidate_assessment' not in all_keys(payload)
        assert 'assessment_context' not in all_keys(payload)
        assert bool(payload['confirmed_matches'] or payload['needs_confirmation']) is expected
        snapshot=session.scalar(select(RentalRecommendationSnapshot).where(RentalRecommendationSnapshot.workflow_run_id==run.id))
        assert snapshot.response_payload==payload
        saved_id=snapshot.id
    with agent.factory() as session:
        current=RecommendationService(session).current(user_id=USER_ID,task_id=agent.task).json_payload()
        assert current['binding']['context_current'] is True
        assert current|{'binding':current['binding']|{'context_current':payload['binding']['context_current']}}==payload
        assert session.get(RentalRecommendationSnapshot,saved_id).response_payload==payload
    # Known v1 authority predates satisfaction-vs-clearance semantics.
    with agent.factory.begin() as session:
        snapshot=session.get(RentalRecommendationSnapshot,saved_id)
        old_policy=deepcopy(snapshot.response_payload)
        old_policy['binding']['assessment_policy_version']='rental-candidate-assessment-v1'
        snapshot.response_payload=old_policy
    with agent.factory() as session:
        assert RecommendationService(session).current(user_id=USER_ID,task_id=agent.task).binding.context_current is False
        assert session.get(RentalRecommendationSnapshot,saved_id).response_payload==old_policy
    # Older payload is preserved, but never silently upgraded to current.
    with agent.factory.begin() as session:
        snapshot=session.get(RentalRecommendationSnapshot,saved_id)
        legacy=deepcopy(snapshot.response_payload)
        for key in ('assessment_policy_version','assessment_context_identity','candidate_assessment_revisions'):legacy['binding'].pop(key,None)
        snapshot.response_payload=legacy
    with agent.factory() as session:
        assert RecommendationService(session).current(user_id=USER_ID,task_id=agent.task).binding.context_current is False
        assert session.get(RentalRecommendationSnapshot,saved_id).response_payload==legacy


def test_actual_http_source_only_roundtrip_replay_does_not_rerun_model_or_search(agent,monkeypatch):  # noqa: F811
    from test_conversation_agent_postgres import post, repair_only_review

    from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun
    repair_only_review(monkeypatch)
    state=household()
    raw='三个人住1800一个月，单人价格请询问。'
    with agent.factory.begin() as session:
        source=ListingSource(id=uuid4(),source_type='manual',name='SPEC095 native replay source')
        session.add(source);session.flush()
        session.add(Listing(source_id=source.id,external_listing_id=str(uuid4()),listing_type='room',status='active',
            publication_status='published',published_at=datetime.now(UTC),
            unit=Unit(property=Property(name='Boon Keng',address='Boon Keng',property_type='hdb_block')),
            observations=[ListingObservation(observed_at=datetime.now(UTC),title='普通房',description=raw,asking_rent=1800,
                currency='SGD',max_occupants=2,source_provenance='approved',normalization_rule_set_version='spec-002-v1',normalization_metadata={'fields':{}})]))
        session.flush();rebuild_search_projection(session)
        task=session.get(UserTask,agent.task);task.preference_state=state.model_dump(mode='json');task.preference_revision=state.revision
    agent.actions.extend([
        {'action':'tools','calls':[{'tool':'listings.search'}]},
        {'action':'answer','reply':'这些是待核实的广告来源，不是适合你的房源推荐。当前人数适用的完整月租仍需核实，不能认定符合预算。','listing_ids':[],'citations':['homes:1']},
    ])
    message='请只查看已有房源广告来源，不推荐给我，也不要测路线。';mid=uuid4().hex
    first=post(agent,message,revision=state.revision,message_id=mid)
    assert first.status_code==200,first.text
    body=first.json();calls=len(agent.calls)
    assert (body.get('recommendation') or {}).get('confirmed_matches',[])==[]
    with agent.factory() as session:
        before=list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id==body['workflow_run_id'])))
        assert before and all(r.tool_name=='listings.search' for r in before)
        assert len(list(session.scalars(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id==agent.task))))==1

    replay=post(agent,message,revision=state.revision,message_id=mid)
    assert replay.status_code==200 and replay.json()['replayed'] is True
    assert replay.json()['reply']==body['reply']
    assert replay.json().get('recommendation')==body.get('recommendation')
    assert len(agent.calls)==calls
    with agent.factory() as session:
        assert len(list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id==body['workflow_run_id']))))==len(before)
        assert len(list(session.scalars(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id==agent.task))))==1


@pytest.mark.parametrize('hard,matches', [(False,False),(False,True),(True,False),(True,True)])
def test_actual_soft_and_hard_predicate_consumers_keep_source_relation(agent,hard,matches):  # noqa: F811
    from api.domain.advisor_ranking import rank_search_result
    from api.domain.preferences import PreferenceValue
    from api.services.candidate_evaluation import evaluate_task_candidates
    from api.services.rental_search import search_request_for_preferences

    state=household().model_copy(update={'values':(*household().values,
        PreferenceValue(field='cooking.required',value=True,strength='hard' if hard else 'soft',
            source_message_id='u',evidence_text='需要正常做饭'))})
    raw='普通房1300/月。'+('可以正常做饭。' if matches else '不可以煮饭。')
    with agent.factory.begin() as session:
        source=ListingSource(id=uuid4(),source_type='manual',name='SPEC095 real source predicate')
        session.add(source);session.flush()
        listing=Listing(source_id=source.id,external_listing_id=str(uuid4()),listing_type='room',status='active',
            publication_status='published',published_at=datetime.now(UTC),
            unit=Unit(property=Property(name='Boon Keng',address='Boon Keng',property_type='hdb_block')),
            observations=[ListingObservation(observed_at=datetime.now(UTC),title='普通房',description=raw,
                asking_rent=1300,currency='SGD',max_occupants=2,cooking_allowed=matches,
                source_provenance='approved',normalization_rule_set_version='spec-002-v1',normalization_metadata={'fields':{}})])
        session.add(listing);session.flush();rebuild_search_projection(session)
        task=session.get(UserTask,agent.task);task.preference_state=state.model_dump(mode='json');task.preference_revision=state.revision
        request=search_request_for_preferences(state,infer_legacy_evidence=False)
        ctx=CandidateAssessmentContext(state=state,owner_id=str(USER_ID),task_id=str(agent.task),catalog_revision=_projection_metadata(session).catalog_revision)
        result=search_listings(session,request,only_listing_ids=(listing.id,),assessment_context=ctx)
        matrix=evaluate_task_candidates(session,owner=USER_ID,task_id=agent.task,expected_revision=state.revision,listing_ids=(listing.id,))
        cook=next(c for c in matrix[0].criteria if c.criterion.value=='cooking.required')
        assert cook.result==('pass' if matches else 'fail')
        assert bool(result.listings) is (matches or not hard)
        ranked=rank_search_result(state,result)
        if ranked.listings:
            assert ranked.listings[0].advisor_group==('primary' if matches else 'alternative')
        run=RentalWorkflowRun(task_id=agent.task,client_message_id=uuid4().hex,request_hash='b'*64,
            expected_preference_revision=state.revision,status='completed',phase='completed',max_tool_calls=4,
            time_budget_ms=settings.WORKFLOW_TIME_BUDGET_MS,deadline_at=datetime.now(UTC)+timedelta(milliseconds=settings.WORKFLOW_TIME_BUDGET_MS))
        session.add(run);session.flush()
        experience=RecommendationService(session).build_and_store(user_id=USER_ID,task_id=agent.task,
            workflow_run_id=run.id,state=state,search_request=request,search_result=ranked)
        cards=(*experience.confirmed_matches,*experience.needs_confirmation)
        assert bool(cards) is (matches or not hard)
        if not matches:
            assert not any('做饭' in text and '相符' in text for card in cards for text in card.satisfied)
            assert not cards or any('做饭' in text for card in cards for text in card.tradeoffs)
    with agent.factory() as session:
        current=RecommendationService(session).current(user_id=USER_ID,task_id=agent.task)
        assert current.binding.context_current is True

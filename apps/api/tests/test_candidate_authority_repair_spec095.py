"""Preserved low-level math is not current authority; derived proof stays owned."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_candidate_authority_spec095 import context, room
from test_rental_progressive_contract import state

from api.commute.advisor_evaluation import apply_route_evidence
from api.domain.advisor_facts import PreferenceFact
from api.domain.advisor_ranking import rank_search_result
from api.domain.candidate_evaluation import (
    CandidateEvaluation,
    ListingFactEvidence,
    evaluate_candidate,
)
from api.domain.conversation_agent import ConversationContext
from api.domain.rental_decision import (
    ASSESSMENT_POLICY_VERSION,
    CandidateAssessmentContext,
    assess_candidate,
    assessment_input,
    assessment_is_current,
)
from api.domain.screening import DecisionStatus
from api.domain.search import ListingSearchResult, SearchScreening
from api.services.conversation_tools import ConversationTools
from api.services.rental_search import search_request_for_preferences


def route_fixture(*, hard=True, owned=True):
    accepted = state(('household.occupants',1,'hard','一个人住'),
        ('budget.max_monthly_sgd',1500,'hard','预算1500'),
        ('commute.max_minutes',30,'hard' if hard else 'soft','通勤30分钟'))
    raw = room(description='普通房，只限1人，单人900/月。',price=Decimal(900))
    request=search_request_for_preferences(accepted,infer_legacy_evidence=False)
    ctx=CandidateAssessmentContext(state=accepted,criteria=request.criteria,catalog_revision='unavailable',
        owner_id='owner' if owned else None,task_id='task' if owned else None)
    decision=assess_candidate(assessment_input(raw),ctx)
    row=raw.model_copy(update={'screening':SearchScreening(**decision.screening_result.model_dump()),'candidate_assessment':decision})
    result=ListingSearchResult(rule_set_version='m05-search-v1',total=1,listings=(row,))
    route=SimpleNamespace(id=uuid4(),listing_id=row.listing_id,user_id='owner' if owned else None,task_id='task' if owned else None,
        preference_revision=accepted.revision,status='available',total_seconds=600,stale=False,
        expires_at=datetime.now(UTC)+timedelta(minutes=5),evidence={},cache_key='a'*64,mode='transit',
        time_semantics='depart_at',travel_at=datetime.now(UTC),timezone='Asia/Singapore',destination_id=uuid4(),
        origin_geo_fact_id=uuid4(),max_walk_distance_m=800,max_transfers=3)
    return accepted,row,result,route


def test_generic_typed_matrix_is_explicitly_source_calculation_not_current_fit():
    now=datetime.now(UTC)
    pref=PreferenceFact(field='budget.max_monthly_sgd',value=1500,strength='hard',status='confirmed',task_revision=1)
    result=evaluate_candidate(listing_id=uuid4(),preferences=(pref,),facts={'monthly_rent_sgd':ListingFactEvidence(
        value=900,status='present',reference='observation:field',revision='1',observed_at=now)},catalog_revision='c',as_of=now)
    assert result.group=='verified' and result.comparison_scope=='source_filter'
    legacy=result.model_dump();legacy.pop('comparison_scope')
    assert CandidateEvaluation.model_validate(legacy).comparison_scope=='legacy_unqualified'
    raw=room(description='三个人住1800一个月，单人价格请询问。',price=Decimal(1800))
    assert assess_candidate(assessment_input(raw),context()).qualified_monthly_price is None


@pytest.mark.parametrize('old',['rental-candidate-assessment-v1','rental-candidate-assessment-v2','rental-candidate-assessment-v3'])
def test_old_assessment_policy_is_never_current_or_silently_upgraded(old):
    raw=room(description='单人900/月。',price=Decimal(900));decision=assess_candidate(assessment_input(raw),context())
    assert ASSESSMENT_POLICY_VERSION=='rental-candidate-assessment-v4'
    assert assessment_is_current(decision,raw)
    prior=decision.model_copy(update={'assessment_policy_version':old});before=prior.model_dump_json()
    assert not assessment_is_current(prior,raw)
    assert prior.model_dump_json()==before


@pytest.mark.parametrize('hard',[True,False])
def test_validated_route_survives_producer_and_ranking_without_second_interpretation(hard):
    accepted,row,result,route=route_fixture(hard=hard)
    ranked=apply_route_evidence(accepted,result,{row.listing_id:route})
    actual=ranked.listings[0]
    assert actual.advisor_group=='primary', actual.candidate_assessment.model_dump(mode='json')
    assert actual.advisor_evaluation.comparison_scope=='current_party'
    assert actual.validated_route_evidence.expires_at==route.expires_at
    decision=actual.candidate_assessment
    assert assessment_is_current(decision,actual,accepted)
    assert next(c for c in decision.candidate_evaluation.criteria if c.criterion=='commute.max_minutes').result=='pass'
    from api.domain.search import SearchListing, restore_server_search_result
    from api.services.rental_task_lifecycle import json_value
    payload=json_value(ranked)
    with pytest.raises(ValueError,match='SERVER_DERIVED_SEARCH_EVIDENCE_NOT_PUBLIC_INPUT'):
        SearchListing.model_validate(json_value(actual))
    restored=restore_server_search_result(payload,owner_id='owner',task_id='task').listings[0]
    assert restored.validated_route_evidence==actual.validated_route_evidence
    assert assessment_is_current(restored.candidate_assessment,restored,accepted)
    assert rank_search_result(accepted,ranked).listings[0].advisor_group=='primary'


@pytest.mark.parametrize('fault',['expired','foreign_owner','foreign_task','stale_revision','foreign_listing','no_expiry','no_scenario'])
def test_route_current_authority_requires_bounded_owned_scenario(fault):
    accepted,row,result,route=route_fixture()
    if fault=='expired':route.expires_at=datetime.now(UTC)-timedelta(seconds=1)
    elif fault=='foreign_owner':route.user_id='foreign'
    elif fault=='foreign_task':route.task_id='foreign'
    elif fault=='stale_revision':route.preference_revision=accepted.revision+1
    elif fault=='foreign_listing':route.listing_id=uuid4()
    elif fault=='no_expiry':route.expires_at=None
    else:route.cache_key=None
    ranked=apply_route_evidence(accepted,result,{row.listing_id:route})
    assert ranked.listings[0].advisor_group=='pending'
    assert next(c for c in ranked.listings[0].advisor_evaluation.criteria if c.criterion=='commute.max_minutes').result=='unknown'


@pytest.mark.parametrize('basis',['assumed','estimated'])
def test_estimate_or_reference_does_not_discharge_hard_commute(basis):
    accepted,row,result,route=route_fixture()
    if basis=='assumed':route.evidence={'destination_reference':{'assumed':True}}
    ranked=apply_route_evidence(accepted,result,{row.listing_id:route},estimated=basis=='estimated')
    assert ranked.listings[0].advisor_group=='pending'


def test_unowned_expiryless_pure_calculation_is_not_reusable_current_proof():
    accepted,row,result,route=route_fixture(owned=False)
    del route.expires_at
    out=apply_route_evidence(accepted,result,{row.listing_id:route}).listings[0]
    assert out.advisor_group=='primary', out.candidate_assessment.model_dump(mode='json')  # preserved low-level comparison contract
    assert out.advisor_evaluation.comparison_scope=='source_filter'
    private=out.validated_route_evidence
    owned_context=out.candidate_assessment.assessment_context.model_copy(update={'owner_id':'actual','task_id':'actual'})
    assert not private.applies(assessment_input(out),owned_context,datetime.now(UTC))
    from api.domain.listing_claims import assess_listing_claims
    assert not any('通勤条件' in text for text in assess_listing_claims(out,out.candidate_assessment).comparisons)


def test_private_route_reference_string_does_not_grant_observation():
    accepted,row,result,_=route_fixture()
    # A source/old derived row is not accepted as a typed route observation.
    decisions=tuple(d.model_copy(update={'status':DecisionStatus.HARD_PASS,'rule_id':'advisor.route-threshold.v1',
        'evidence':d.evidence.model_copy(update={'normalization_provenance_reference':'private-route:'+str(uuid4())})})
        if d.criterion_id=='preference:commute.max_minutes' else d for d in row.screening.decisions)
    forged=row.model_copy(update={'screening':row.screening.model_copy(update={'decisions':decisions}),'candidate_assessment':None})
    out=rank_search_result(accepted,result.model_copy(update={'listings':(forged,)})).listings[0]
    assert out.advisor_group=='pending'


def test_model_transport_schemas_have_no_server_derived_evidence_input():
    from api.services.conversation_transport import (
        TaskConversationWireStep,
        TaskFinalAnswer,
    )
    for model in [TaskConversationWireStep,TaskFinalAnswer]:
        schema=str(model.model_json_schema())
        assert 'canonical_owner_monthly_source' not in schema and 'validated_route_evidence' not in schema
    tools=ConversationTools(ConversationContext(preferences=context().state),message='一个人找房',message_id='m',user_id='owner',task_id=uuid4())
    assert tools.user_id=='owner'


@pytest.mark.parametrize('key',['canonical_owner_monthly_source','validated_route_evidence','candidate_assessment'])
def test_public_dict_json_and_forged_context_cannot_issue_private_evidence(key):
    import json

    from api.domain.search import SearchListing
    accepted,row,result,route=route_fixture()
    actual=apply_route_evidence(accepted,result,{row.listing_id:route}).listings[0]
    public=actual.model_dump(mode='json');public[key]={'arbitrary':'not a server record'}
    for decoder in (lambda:SearchListing.model_validate(public),
            lambda:SearchListing.model_validate_json(json.dumps(public)),
            lambda:SearchListing.model_validate(public,context={'server_search_evidence':True})):
        with pytest.raises(ValueError,match='SERVER_DERIVED_SEARCH_EVIDENCE_NOT_PUBLIC_INPUT'):
            decoder()


@pytest.mark.parametrize('fault',['foreign_owner','foreign_task','changed_route','changed_context'])
def test_trusted_restore_still_rejects_damaged_or_foreign_private_payload(fault):
    from api.domain.search import restore_server_search_result
    from api.services.rental_task_lifecycle import json_value
    accepted,row,result,route=route_fixture()
    payload=json_value(apply_route_evidence(accepted,result,{row.listing_id:route}))
    owner,task='owner','task'
    if fault=='foreign_owner':owner='foreign'
    elif fault=='foreign_task':task='foreign'
    elif fault=='changed_route':payload['listings'][0]['validated_route_evidence']['total_seconds']=1
    else:payload['listings'][0]['candidate_assessment']['assessment_context']['catalog_revision']='foreign'
    with pytest.raises(ValueError,match='SERVER_SEARCH_EVIDENCE_(?:CONTEXT|IDENTITY)_MISMATCH'):
        restore_server_search_result(payload,owner_id=owner,task_id=task)


def test_trusted_decode_retains_committed_bytes_but_expired_route_is_not_current(monkeypatch):
    from api.domain import rental_decision
    from api.domain.search import restore_server_search_result
    from api.services.rental_task_lifecycle import json_value
    accepted,row,result,route=route_fixture()
    payload=json_value(apply_route_evidence(accepted,result,{row.listing_id:route}))
    from copy import deepcopy
    before=deepcopy(payload)
    real=datetime
    class Future(real):
        @classmethod
        def now(cls,tz=None):return route.expires_at+timedelta(seconds=1)
    monkeypatch.setattr(rental_decision,'datetime',Future)
    actual=restore_server_search_result(payload,owner_id='owner',task_id='task').listings[0]
    assert payload==before
    assert not assessment_is_current(actual.candidate_assessment,actual,accepted)
    current=assess_candidate(assessment_input(actual),actual.candidate_assessment.assessment_context)
    assert next(c for c in current.candidate_evaluation.criteria if c.criterion=='commute.max_minutes').result=='unknown'


@pytest.mark.parametrize('budget,positive',[(None,False),(1500,True),(500,False)])
def test_known_party_price_is_a_fact_not_an_unrequested_or_failed_budget_match(budget,positive):
    from api.services.recommendations import RecommendationService
    values=[('household.occupants',1,'hard','一个人住')]
    if budget is not None:values.append(('budget.max_monthly_sgd',budget,'hard',f'最多{budget}'))
    accepted=state(*values)
    request=search_request_for_preferences(accepted,infer_legacy_evidence=False)
    raw=room(description='普通房，只限1人，单人900/月。',price=Decimal(900))
    ctx=CandidateAssessmentContext(state=accepted,criteria=request.criteria,owner_id='owner',task_id='task')
    decision=assess_candidate(assessment_input(raw),ctx)
    actual=raw.model_copy(update={'candidate_assessment':decision,'screening':SearchScreening(**decision.screening_result.model_dump())})
    card=RecommendationService._candidate(actual,None,decision=decision)
    assert bool([s for s in card.satisfied if '预算' in s and ('范围内' in s or '相符' in s)]) is positive
    assert any('900' in text for text in (*card.satisfied,*card.unknowns))
    if budget is None:assert not any('预算' in text or '月租' in text for text in card.satisfied)
    if budget==500:assert decision.eligibility=='excluded'


@pytest.mark.parametrize('requested', [False, True])
def test_complete_legacy_unknown_cannot_invent_unrequested_date_requirement(requested):
    from test_listing_claims import listing

    from api.domain.rental_decision import decision_evidence
    raw = listing(value=None, status='UNKNOWN')
    accepted = state()
    if requested:
        # Use the actual persisted preference field, not a fabricated source flag.
        from api.domain.preferences import PreferenceField
        accepted = state((PreferenceField.MOVE_IN_DATE_RANGE.value, {'earliest': '2026-11-01', 'latest': '2026-11-20'}, 'hard', '最迟11月20日入住'))
    decision = decision_evidence(raw, accepted)
    date_work = [c for c in decision.conditions if c.topic == 'required_source_evidence' and c.field == 'availability_date']
    assert bool(date_work) is requested


def test_canonicalization_is_idempotent_and_never_replenishes_conflicting_room_price():
    from test_rental_price_evidence import household

    from api.domain.normalization import FieldStatus
    from api.domain.rental_decision import decision_evidence
    raw = room(description='小房S$980/月，普通房S$1180', price=Decimal(1180))
    original = raw.model_dump_json()
    first = assessment_input(raw)
    assert first.monthly_rent_sgd is None
    assert first.field_statuses['monthly_rent_sgd'] == FieldStatus.AMBIGUOUS.value
    for _ in range(3):
        again = assessment_input(first)
        assert again == first
        assert again.source_identity == first.source_identity
        first = again
    result = decision_evidence(raw, household())
    assert result.qualified_monthly_price is None and result.comparable_monthly_total is None
    assert raw.model_dump_json() == original


@pytest.mark.parametrize('hard', [False, True])
def test_asymmetric_route_options_use_actual_median_and_keep_estimate_basis(hard):
    accepted, row, result, route = route_fixture(hard=hard)
    route.evidence = {'itineraries': [{'total_seconds': seconds, 'walking_seconds': 0,
        'transfers': 0, 'legs': []} for seconds in (1200, 1500, 6000)]}
    out = apply_route_evidence(accepted, result, {row.listing_id: route}, estimated=True).listings[0]
    assert out.validated_route_evidence.total_seconds == 1500
    assert out.validated_route_evidence.option_count == 3
    assert out.validated_route_evidence.statistic == 'median'
    item = next(d for d in out.screening.decisions if d.criterion_id == 'preference:commute.max_minutes')
    assert item.status.value == ('UNKNOWN' if hard else 'SOFT_MATCH')
    assert '3个可用方案' in item.explanation and '中位数' in item.explanation
    assert '已验证' not in item.explanation
    assert route.total_seconds == 600


def test_unvalidated_route_object_cannot_publish_reference_duration_on_card():
    from api.services.recommendations import RecommendationService
    _accepted, row, _result, route = route_fixture()
    route.total_seconds = 4320
    card = RecommendationService._candidate(row, route, route_validated=False, decision=row.candidate_assessment)
    assert card.route_evidence_id is None
    assert not any('72分钟' in t for t in (*card.satisfied, *card.unknowns))

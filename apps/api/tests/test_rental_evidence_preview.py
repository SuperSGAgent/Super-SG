from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_candidate_pool import fixture_pool

from api.services.conversation_agent import bind_execution_evidence, validate_answer
from api.services.rental_evidence_preview import observed_preview


def measured_pool():
    t, rows = fixture_pool(2)
    from test_rental_constraint_fidelity import preference

    from api.domain.preference_identity import state_identity
    from api.domain.preferences import PreferenceState
    t.state=PreferenceState(values=(preference("budget.max_monthly_sgd",1500), preference("household.occupants",1)))
    t.search_identity=state_identity(t.state)
    t.task_id=uuid4();t.original=deepcopy(t.state);t.message='不用做饭也可以';t.sources={};t.source_listing_ids={}
    t.search_result.projection=SimpleNamespace(catalog_revision='catalog-A')
    for index,row in enumerate(rows):
        row.address='文礼';row.observation_id=uuid4();row.advisor_group='pending'
        # This is a monthly-price-positive route fixture, not a bare-price test.
        row.title='Synthetic common room';row.description='普通房月租1000新币。'
        row.rental_mode='shared';row.room_privacy='private_room'
        source=f'source-{index+1}';t.sources[source]={'tool':'commute.check'};t.source_listing_ids[source]={row.listing_id}
        t.observations[source]={'tool':'commute.check','status':'succeeded',
            'preference_identity':t.search_identity,'listing':{'listing_id':str(row.listing_id)},
            'measured_reference_route':True,'measurement_scope':'reference_endpoints_not_property_doorstep',
            'binding':{'task_id':str(t.task_id),'listing_id':str(row.listing_id),'observation_id':str(row.observation_id),
                       'catalog_revision':'catalog-A','preference_revision':t.original.revision},
            'origin_reference':{'label':'Boon Lay MRT'},'destination_reference':{'label':'NTU'},
            'destination_assumption':'以行政楼为参考，不是实际教室。',
            'route':{'mode':'transit','travel_at':'2026-10-26T08:30:00+08:00',
                     'expires_at':(datetime.now(UTC)+timedelta(minutes=10)).isoformat(),
                     'itineraries':[{'total_seconds':1680,'walking_seconds':120,'transfers':1,'legs':[]}]}}
    return t,rows


def test_partial_source_preview_has_exact_duplicate_spans_and_no_price_or_match_claim():
    t,rows=measured_pool();before=deepcopy(t.observations)
    answer=bind_execution_evidence(observed_preview(t),t);validate_answer(answer,t)
    assert answer.intent=='preview' and answer.listing_ids==tuple(r.listing_id for r in rows)
    assert answer.reply.count('大概28分钟')==2 and '完整比较尚未完成' in answer.reply
    assert '预算内' not in answer.reply and 'S$' not in answer.reply
    assert answer.travel_references[0].reply_start!=answer.travel_references[1].reply_start
    assert t.observations==before


@pytest.mark.parametrize('problem',['state','task','catalog','revision','observation','expiry','unmeasured','over_goal','hard_conflict','unseen'])
def test_invalid_scope_or_unknown_route_never_becomes_a_source_preview(problem):
    t,rows=measured_pool()
    for source in t.observations.values():
        if problem=='state':source['preference_identity']='changed'
        elif problem=='task':source['binding']['task_id']=str(uuid4())
        elif problem=='catalog':source['binding']['catalog_revision']='old'
        elif problem=='revision':source['binding']['preference_revision']+=1
        elif problem=='observation':source['binding']['observation_id']=str(uuid4())
        elif problem=='expiry':source['route']['expires_at']='2000-01-01T00:00:00+00:00'
        elif problem=='unmeasured':source['measured_reference_route']=False
        elif problem=='over_goal':source['reference_goal_comparison']='over_reference_goal'
    for row in rows:
        if problem=='hard_conflict':row.hard_failure_reasons=('tenant_conflict',)
    if problem=='unseen':t.observed_listing_ids=set()
    assert observed_preview(t) is None


def test_multi_option_preview_recomputes_mean_not_advertised_or_cached_number():
    t,_=measured_pool()
    for source in t.observations.values():
        source['route']['itineraries'].append({'total_seconds':1800,'walking_seconds':180,'transfers':1,'legs':[]})
        source['reference_minutes']=999
    answer=bind_execution_evidence(observed_preview(t),t);validate_answer(answer,t)
    assert answer.reply.count('大概29分钟')==2
    assert all(r.kind=='route_mean' and r.minutes==29 for r in answer.travel_references)


def test_fallback_cannot_replace_the_already_selected_comparison_ids():
    t,rows=measured_pool()
    selected=(rows[1].listing_id,)
    answer=bind_execution_evidence(observed_preview(t,listing_ids=selected),t)
    validate_answer(answer,t)
    assert answer.listing_ids==selected and len(answer.travel_references)==1
    assert observed_preview(t,listing_ids=(uuid4(),)) is None

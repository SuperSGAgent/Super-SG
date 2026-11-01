"""User decision dimensions and negative measurements retain independent gold."""
import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from test_advisor_ranking import inventory
from test_progressive_recommendations import _listing

from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.rental_decision import decision_evidence
from api.services.conversation_agent import bind_execution_evidence, validate_answer
from api.services.rental_completion import blocked_answer
from api.services.rental_completion_delivery import (
    completion_evidence_answer,
    is_canonical_completion_evidence,
)

GOLD=json.loads((Path(__file__).parent/'fixtures/rental_decision_coverage_gold.json').read_text())


def gold_tools():
    raw=GOLD['hard_goal']
    state=PreferenceState.model_validate(raw['state']).model_copy(update={'revision':0})
    rows=[]
    for item in raw['children']:
        r=item['row'];description=r['source_excerpt']or''
        rows.append(_listing(eligibility='needs_confirmation',rent=r['monthly_rent_sgd'] or 1200).model_copy(update={
            'listing_id':UUID(r['listing_id']),'observation_id':UUID(r['observation_id']),
            'title':r['title'],'address':r['address'],'description':description,'source_url':r['source_url'],
            'two_occupant_rent_sgd':Decimal(r['two_occupant_rent_sgd']) if r['two_occupant_rent_sgd']is not None else None,
            'advisor_evidence':inspect_candidate(title=r['title'],description=description,listing_type='room',metadata={})}))
    result=inventory(*rows).model_copy(update={'projection':SimpleNamespace(catalog_revision='current')})
    tools=SimpleNamespace(state=state,original=state,task_id=uuid4(),message=raw['message'],
        search_result=result,search_identity=state_identity(state),search_is_partial=False,search_paused=False,
        search_locality=SimpleNamespace(reference_address='NTU business school'),
        observed_listing_ids={r.listing_id for r in rows},sources={'ads':{'tool':'listings.search'}},
        source_listing_ids={'ads':{r.listing_id for r in rows}},observations={},notes={},journey=None,
        user_reports=(raw['message'],))
    tools.decision=lambda row:decision_evidence(row,tools.state,reports=tools.user_reports)
    tools.observations['ads']={'tool':'listings.search','status':'succeeded','preference_identity':tools.search_identity,
        'catalog_revision':'current','binding':{'task_id':str(tools.task_id)},
        'listings':[{'listing_id':str(r.listing_id),'observation_id':str(r.observation_id),'description':r.description}for r in rows]}
    children=[]
    for index,(item,row)in enumerate(zip(raw['children'],rows,strict=True)):
        child=deepcopy(item['measurement']);handle=f'route-{index}'
        child.update(tool='commute.check',preference_identity=tools.search_identity,
            listing={'listing_id':str(row.listing_id),'observation_id':str(row.observation_id)})
        child['binding']={**child.get('binding',{}),'task_id':str(tools.task_id),'listing_id':str(row.listing_id),
            'observation_id':str(row.observation_id),'catalog_revision':'current','preference_revision':0}
        if child.get('route'):
            child['route']['expires_at']=(datetime.now(UTC)+timedelta(minutes=5)).isoformat()
        tools.observations[handle]=child;tools.sources[handle]={'tool':'commute.check'}
        tools.source_listing_ids[handle]={row.listing_id};children.append(child)
    tools.observations['batch']={'tool':'commute.compare','status':'succeeded','catalog_revision':'current',
        'preference_identity':tools.search_identity,'binding':{'task_id':str(tools.task_id)},
        'selected_ids':[str(r.listing_id)for r in rows],'route_observations':children}
    return tools,rows


def test_actual_two_over_goal_successes_are_delivered_with_party_prices_despite_other_provider_failure():
    tools,_rows=gold_tools()
    answer=blocked_answer(tools,'RENTAL.SELECTED_COMMUTE_UNAVAILABLE')
    assert is_canonical_completion_evidence(answer,tools)
    assert not answer.listing_ids and len(answer.travel_references)==2
    assert {round(r.minutes,3)for r in answer.travel_references}=={77.933,64.008}
    assert '78分钟' in answer.reply and '64分钟' in answer.reply
    assert '两人总月租S$1200' in answer.reply and '两人总月租S$1500' in answer.reply
    assert answer.reply.count('不建议选择')==2
    assert '查询失败' in answer.reply and '不能把查询失败当作不合适' in answer.reply
    assert '不是全市场无房' in answer.reply
    validate_answer(bind_execution_evidence(answer,tools),tools)


@pytest.mark.parametrize('change',['expired','foreign','state','catalog','observation','source_pending','wrong_party','unknown_goal'])
def test_no_stale_foreign_mixed_party_or_unproved_numeric_rejection(change):
    tools,rows=gold_tools()
    for source in tools.observations.values():
        if source.get('tool')!='commute.check':continue
        if change=='expired'and source.get('route'):source['route']['expires_at']='2000-01-01T00:00:00+00:00'
        elif change=='foreign':source['binding']['task_id']=str(uuid4())
        elif change=='state':source['preference_identity']='wrong-state'
        elif change=='catalog':source['binding']['catalog_revision']='old'
        elif change=='observation':source['binding']['observation_id']=str(uuid4())
    if change in {'source_pending','wrong_party'}:
        current=[]
        for row in rows:
            description='普通房报价1200，周期未说明。'if change=='source_pending'else'仅单人住1200/月，普通房仅限一人。'
            current.append(row.model_copy(update={'description':description,
                'advisor_evidence':inspect_candidate(title=row.title,description=description,listing_type='room',metadata={})}))
        tools.search_result=tools.search_result.model_copy(update={'listings':tuple(current)})
    elif change=='unknown_goal':
        tools.state=tools.state.model_copy(update={'values':tuple(v for v in tools.state.values if v.field.value!='commute.max_minutes')})
        tools.search_identity=state_identity(tools.state)
    answer=completion_evidence_answer(tools)
    if change in {'source_pending','wrong_party'}:
        assert answer is not None and len(answer.travel_references)==2
        assert '两人总月租' not in answer.reply and '月租口径仍待核实' in answer.reply
        validate_answer(bind_execution_evidence(answer,tools),tools)
    else:
        assert answer is None


def test_tampered_negative_route_number_never_borrows_typed_canonical_authority():
    tools,_=gold_tools();answer=completion_evidence_answer(tools)
    assert answer is not None
    forged=answer.model_copy(update={'reply':answer.reply.replace('78分钟','8分钟')})
    assert not is_canonical_completion_evidence(forged,tools)
    with pytest.raises(ValueError):
        validate_answer(forged,tools)


def test_saved_private_bathroom_comparison_answers_both_unknowns_from_actual_round6_sources():
    from test_rental_constraint_fidelity import preference

    from api.services.rental_advice_comparison import comparison_text
    rows=[]
    for raw in GOLD['private_bathroom']['rows']:
        rows.append(_listing(eligibility='needs_confirmation',rent=1200).model_copy(update={**raw,
            'advisor_evidence':inspect_candidate(title=raw['title'],description=raw['description'],listing_type='room',metadata={})}))
    state=PreferenceState(values=(preference('private_bathroom.required',True).model_copy(update={'strength':'soft'}),))
    text=comparison_text(tuple((row,None,None,None,None)for row in rows),state=state)
    assert '第1项的独立卫生间证据仍不足' in text and '第2项的独立卫生间证据仍不足' in text
    assert text.count('不等于没有')>=2 and '未配独立卫生间' not in text


def test_requested_dimension_preserves_positive_negative_and_unknown_without_strength_routing():
    from test_rental_constraint_fidelity import preference

    from api.services.rental_advice_comparison import comparison_text
    rows=[]
    for description in ('普通房单人1300/月，房间有独立卫生间。','普通房单人1300/月，共用卫生间。','普通房单人1300/月。'):
        rows.append(_listing(eligibility='needs_confirmation',rent=1300).model_copy(update={
            'title':'普通房出租','description':description,'advisor_evidence':inspect_candidate(
                title='普通房出租',description=description,listing_type='room',metadata={})}))
    state=PreferenceState(values=(preference('private_bathroom.required',True),))
    text=comparison_text(tuple((row,None,None,None,None)for row in rows),state=state)
    assert '第1项广告明确写有独立卫生间' in text
    assert '第2项广告明确写无独立卫生间' in text
    assert '第3项的独立卫生间证据仍不足' in text


def test_negative_completion_never_suppresses_a_current_source_qualified_within_goal_measurement():
    from api.commute.comparison import compare_itineraries
    from api.services.rental_completion import _renderable_measured_subset

    tools,_=gold_tools()
    source=tools.observations['route-0']
    source['reference_goal_comparison']='within_reference_goal'
    source['route']['itineraries']=[{'total_seconds':1200,'walking_seconds':0,'transfers':0,'legs':[]}]
    source['route']['comparison']=compare_itineraries(source['route']['itineraries'])
    assert _renderable_measured_subset(tools)
    assert completion_evidence_answer(tools)is None


def test_negative_delivery_price_tamper_still_uses_exact_source_party_guard():
    from api.services.rental_price_validation import validate_advertised_monthly_prices

    tools,_=gold_tools();answer=completion_evidence_answer(tools)
    assert answer is not None
    forged=answer.model_copy(update={'reply':answer.reply.replace('两人总月租S$1200','两人总月租S$900')})
    assert not is_canonical_completion_evidence(forged,tools)
    with pytest.raises(ValueError,match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_advertised_monthly_prices(forged,tools)


def mixed_pending_tools():
    """Independent counterexample: rejected + failed + measured source-pending."""
    from api.commute.comparison import compare_itineraries

    tools,rows=gold_tools()
    row=rows[2]
    description='普通房报价1500，周期和适用人数未说明。'
    rows[2]=row.model_copy(update={'description':description,'advisor_evidence':inspect_candidate(
        title=row.title,description=description,listing_type='room',metadata={})})
    tools.search_result=tools.search_result.model_copy(update={'listings':tuple(rows)})
    route=tools.observations['route-2']
    route['reference_goal_comparison']='within_reference_goal'
    route['route']['itineraries']=[{'total_seconds':1200,'walking_seconds':0,'transfers':0,'legs':[]}]
    route['route']['comparison']=compare_itineraries(route['route']['itineraries'])
    return tools,rows


@pytest.mark.parametrize('chinese',[True,False])
def test_mixed_successful_pending_measurement_is_not_reported_as_unmeasured_or_admitted(chinese):
    from api.services.rental_completion import _renderable_measured_subset
    from api.services.rental_evidence_preview import observed_preview
    from api.services.rental_progressive_gate import personalized_allowed

    tools,rows=mixed_pending_tools()
    if not chinese:tools.message='Please answer in English. Show the current checked results.'
    before=deepcopy(tools.observations)
    assert not personalized_allowed(rows[2],tools)
    assert not _renderable_measured_subset(tools)
    assert observed_preview(tools,listing_ids=[rows[2].listing_id])is None
    answer=completion_evidence_answer(tools)
    assert answer is not None and not answer.listing_ids
    assert {round(r.minutes,3)for r in answer.travel_references}=={77.933,20}
    assert len(answer.route_plans)==2 and is_canonical_completion_evidence(answer,tools)
    if chinese:
        assert '20分钟' in answer.reply and '未超过通勤硬上限' in answer.reply
        assert '月租口径仍待核实' in answer.reply and '不作为推荐' in answer.reply
        assert '查询失败' in answer.reply and '这条通勤尚未完成当前核查' not in answer.reply
    else:
        assert '20 minutes' in answer.reply and 'within your hard commute limit' in answer.reply
        assert 'Party-specific monthly rent remains unconfirmed' in answer.reply
        assert 'not a suitable-home recommendation' in answer.reply and 'route query failed' in answer.reply
        assert 'has not been currently verified' not in answer.reply
    validate_answer(bind_execution_evidence(answer,tools),tools)
    assert tools.observations==before
    forged=answer.model_copy(update={'listing_ids':(rows[2].listing_id,)})
    assert not is_canonical_completion_evidence(forged,tools)
    with pytest.raises(ValueError):validate_answer(forged,tools)


@pytest.mark.parametrize('change',[
    'expired','foreign','stale','state','context','catalog','observation','revision',
    'unregistered','unmapped','unobserved','inactive','missing_itineraries',
])
def test_mixed_pending_numeric_fact_requires_its_own_current_proof(change):
    tools,rows=mixed_pending_tools()
    child=tools.observations['route-2']
    if change=='expired':child['route']['expires_at']='2000-01-01T00:00:00+00:00'
    elif change=='foreign':child['binding']['task_id']=str(uuid4())
    elif change=='stale':child['route']['stale']=True
    elif change=='state':child['preference_identity']='foreign'
    elif change=='context':child['context_identity']='foreign'
    elif change=='catalog':child['binding']['catalog_revision']='old'
    elif change=='observation':child['binding']['observation_id']=str(uuid4())
    elif change=='revision':child['binding']['preference_revision']=999
    elif change=='unregistered':tools.sources.pop('route-2')
    elif change=='unmapped':tools.source_listing_ids['route-2']=set()
    elif change=='unobserved':tools.observed_listing_ids.remove(rows[2].listing_id)
    elif change=='inactive':
        rows[2]=rows[2].model_copy(update={'is_active':False})
        tools.search_result=tools.search_result.model_copy(update={'listings':tuple(rows)})
    elif change=='missing_itineraries':child['route']['itineraries']=[]
    answer=completion_evidence_answer(tools)
    assert answer is not None and not answer.listing_ids
    assert [round(r.minutes,3)for r in answer.travel_references]==[77.933]
    assert '20分钟' not in answer.reply and '未超过通勤硬上限' not in answer.reply
    validate_answer(bind_execution_evidence(answer,tools),tools)

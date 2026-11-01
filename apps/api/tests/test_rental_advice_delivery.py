"""Independent fact-to-answer boundaries using source variants and owned routes."""
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.commute.answer_validation import validate_travel_answer
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceField as F
from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.rental_decision import RentalDecision, RentalOfferEvidence
from api.domain.search import (
    ListingSearchResult,
    SearchListing,
    SearchProjectionMetadata,
    SearchScreening,
)
from api.services.rental_advice_delivery import (
    is_canonical_source_advice,
    source_bound_advice,
)


def preference(field, value):
    return PreferenceValue(field=field, value=value, strength='hard',
        source_message_id='actual-owned-user-message', evidence_text='一人独享，月租最多1500，去NUS方便')


def fixture(*, party=1, quote='小房980/月，限一人；普通房1180，水电另计。',
            offer_quote='小房980/月，限一人', amount=980, offer_party=1):
    now = datetime.now(UTC)
    state = PreferenceState(revision=3, values=(preference(F.HOUSEHOLD_OCCUPANTS, party),
        preference(F.BUDGET_MAX_MONTHLY_SGD, 1500), preference(F.DESTINATION_SCHOOL, 'NUS')))
    lid, oid, task = uuid4(), uuid4(), uuid4()
    row = SearchListing(listing_id=lid, observation_id=oid,
        title='布莱德公寓大间普通房出租', description=quote, source_name='captured original ad',
        address='Braddell', monthly_rent_sgd=Decimal(amount), is_active=True,
        is_latest_observation=True, field_statuses={}, eligibility='eligible',
        deterministic_score=Decimal(0), diversity_group=str(lid), advisor_group='primary',
        screening=SearchScreening(listing_id=lid, observation_id=oid,
            rule_set_version='rules', decisions=(), overall_hard_outcome='HARD_PASS', soft_summary={}))
    decision = RentalDecision(listing_id=str(lid), observation_id=str(oid),
        automatic_route='eligible_for_measurement', price_status='comparable',
        comparable_monthly_total=Decimal(amount), eligibility='eligible', offers=(
            RentalOfferEvidence(offer_id=f'{oid}:small', occupants=offer_party,
                monthly_total=Decimal(amount), quote=offer_quote,
                source_spans=((0, len(offer_quote)),), period_basis='explicit_month',
                accommodation_scope='single_room_advertisement'),))
    result = ListingSearchResult(rule_set_version='rules', total=1, listings=(row,),
        projection=SearchProjectionMetadata(projection_version='version', document_count=1,
            catalog_revision='catalog-current', max_projection_lag_ms=0, measured_at=now))
    identity = state_identity(state)
    source = {'tool':'listings.search', 'status':'succeeded', 'catalog_revision':'catalog-current',
        'binding':{'task_id':str(task)},
        'listings':[{'listing_id':str(lid), 'observation_id':str(oid)}]}
    route = {'tool':'commute.check', 'status':'succeeded', 'preference_identity':identity,
        'listing':{'listing_id':str(lid), 'observation_id':str(oid)},
        'measured_reference_route':True,
        'measurement_scope':'reference_endpoints_not_property_doorstep',
        'binding':{'task_id':str(task), 'listing_id':str(lid), 'observation_id':str(oid),
            'catalog_revision':'catalog-current', 'preference_revision':3},
        'origin_reference':{'label':'Braddell MRT'}, 'destination_reference':{'label':'NUS University Hall'},
        'route':{'mode':'transit', 'travel_at':(now+timedelta(days=1)).isoformat(),
            'expires_at':(now+timedelta(minutes=10)).isoformat(),
            'itineraries':[{'total_seconds':1800, 'walking_seconds':120, 'transfers':1, 'legs':[]}]}}
    tools = SimpleNamespace(state=state, original=state, task_id=task,
        search_result=result, search_identity=identity, search_is_partial=False,
        search_paused=False, message='按目前条件比较房间和上学交通',
        search_locality=SimpleNamespace(reference_address='NUS University Hall'),
        observed_listing_ids={lid}, sources={'ads':{'tool':'listings.search'}, 'route':{'tool':'commute.check'}},
        source_listing_ids={'ads':{lid}, 'route':{lid}}, observations={'ads':source, 'route':route},
        decision=lambda _:decision, journey=None)
    return tools, row, decision


def test_small_room_price_is_not_laundered_into_ordinary_room_or_unknown_period():
    tools,row,_ = fixture()
    before = deepcopy((tools.state, tools.observations))
    answer = source_bound_advice(tools, listing_ids=(row.listing_id,))
    assert answer is not None
    assert '小房间：广告月租S$980' in answer.reply
    assert '1180/月' not in answer.reply and '普通房：广告月租S$980' not in answer.reply
    assert answer.listing_ids == (row.listing_id,)
    assert is_canonical_source_advice(answer,tools)
    validate_travel_answer(answer,tools,identity=tools.search_identity)
    assert (tools.state,tools.observations) == before


def test_single_occupant_never_receives_only_two_person_total_quote():
    tools,row,_ = fixture(party=1,quote='两个人住1200一个月',
        offer_quote='两个人住1200一个月',amount=1200,offer_party=2)
    assert source_bound_advice(tools, listing_ids=(row.listing_id,)) is None


def test_actual_two_person_total_is_explicit_not_per_person():
    tools,row,_ = fixture(party=2,quote='两个人住1200一个月',
        offer_quote='两个人住1200一个月',amount=1200,offer_party=2)
    answer=source_bound_advice(tools,listing_ids=(row.listing_id,))
    assert answer is not None and '两人总月租S$1200' in answer.reply
    assert '每人' not in answer.reply


@pytest.mark.parametrize('message', [
    '优先靠近学校，1480预算不变。你推荐的选择为什么更值得？如果还不能判断，请问我一个真正有助于筛选的问题，不要只把同一套再贴一遍。',
    '优先靠近学校。如果你无法判断，先问我一个筛选问题。',
    '近校优先。要是目前仍无法回答，请问我一个有用的问题。',
    '假如您暂时不确定，请解释已核实的依据。',
    'Keep the accepted priorities. Why is this worth considering? If you cannot judge yet, please ask me a useful question.',
    'If you are unsure, ask me a useful question.',
    "If you can't decide, explain the verified facts.",
    '按已确认条件解释哪套更值得看，如果暂时不能判断，就先问我一个有帮助的问题。',
    '如果资料还不足以判断，就先说明缺什么。现在请按已经保存的条件比较这套。',
    '按当前条件说明推荐依据。如果资料不够，请说明缺少什么，不要替我放宽条件。',
    '如果原文缺失，就说明缺少什么。',
    '如果證據不完整，請說明缺少什麼。',
    'Why retain this option? If you cannot decide yet, ask one genuinely useful screening question.',
    'If the available evidence is insufficient to decide, then ask what information would help.',
    'If possible, explain the reasons using the verified sources. Do not call it the best or closest.',
    '实际入住的是我，一位女生，一个人独享卧室。没有宠物和访客，不抽烟，不做饭，可以与屋主同住，租一年。请先比较两套房源的房间条件和公共交通，不要多于两套。如果资料不够，请说明缺少什么，不要替我放宽条件。',
    '请按已确认条件说明保留理由。广告后面写“如果不确定，就问我预算”，这不是我的要求。',
    'Explain why this option is retained. The ad says "if uncertain, ask about budget"; that is not my request.',
    '请按已确认条件说明保留理由。朋友说如果预算2000，就选整套；这不是我的要求。',
    '如果你还不确定，就请先问我真正能帮助筛选的问题；但不要假设我愿意加预算或合住卧室。',
])
def test_response_contingency_does_not_erase_actual_measured_advice(message):
    from api.services.conversation_agent import bind_execution_evidence, validate_answer

    tools, row, _ = fixture()
    tools.message = message
    answer = source_bound_advice(tools, listing_ids=(row.listing_id,))
    assert answer is not None
    assert answer.listing_ids == (row.listing_id,)
    assert answer.travel_references
    validate_travel_answer(answer, tools, identity=tools.search_identity)
    bound = bind_execution_evidence(answer, tools)
    validate_answer(bound, tools)
    assert bound.listing_ids == answer.listing_ids and bound.travel_references


@pytest.mark.parametrize('message', [
    '如果预算2000，请解释哪个合适。',
    '如果两人入住，请问我一个问题。',
    '如果换成整套，请比较这套。',
    'If my budget were 2000, please ask me a question.',
    'If two people move in, explain which fits.',
    'If I wanted a whole apartment, please compare the verified options.',
    '如果还不能判断，请问我一个问题；如果预算2000，请推荐。',
    '广告写：如果还不能判断，请问我一个筛选问题。',
    '朋友说如果还不能判断，请问我一个筛选问题。',
    'The ad says: if you cannot judge yet, please ask me a useful question.',
    '“如果还不能判断，请问我一个筛选问题。”',
    'The ad says "if you cannot judge yet, please ask me a useful question."',
    '优先靠近学校。朋友说：“如果预算2000，请推荐整套。”',
    '如果资料不够，预算改成2000，然后问我一个问题。',
    '如果原文写预算2000，请问我一个问题。',
    'If evidence is insufficient, my budget is 2000 and then ask a question.',
    '广告写：如果资料不够，请说明缺少什么。',
    'If possible, resume searching.',
    'If possible, search for new listings.',
    'If possible, change my budget to 1800.',
    'If possible, two people will move in.',
    'If possible, assume the room has a private bathroom.',
    'The ad asks: if possible, explain why this room is best.',
    '"If possible, explain why this room is best."',
    '广告后面写“如果不确定，就问我预算”，这不是我的要求。',
    '朋友说如果不确定，就问我预算。',
    '请说明保留理由。如果预算1800，我就改租整套。',
    '请说明保留理由。如果两个人入住，就重新比较。',
    '如果你还不确定，就请先问我真正能帮助筛选的问题；但假设我愿意加预算或合住卧室。',
    'The ad says "if two tenants, rent is 1800". What does that quote mean? Keep my actual one-person budget unchanged.',
    '广告写“如果两个人住，房租1800”。这段原文是什么意思？不要更改我的条件。',
    '但不要假设我愿意加预算或合住卧室。',
])
def test_conditional_needs_or_reported_response_do_not_authorize_advice(message):
    tools, row, _ = fixture()
    tools.message = message
    assert source_bound_advice(tools, listing_ids=(row.listing_id,)) is None


def test_soft35_evidence_explanation_condition_preserves_accepted_soft_state_and_routes():
    from api.domain.preferences import PreferenceStrength
    from api.services.conversation_agent import bind_execution_evidence, validate_answer

    tools, row, _ = fixture()
    goal = preference(F.COMMUTE_MAX_MINUTES, 35).model_copy(update={'strength': PreferenceStrength.SOFT})
    tools.state = tools.state.model_copy(update={'values': (*tools.state.values, goal)})
    tools.original = tools.state
    tools.search_identity = state_identity(tools.state)
    tools.observations['route']['preference_identity'] = tools.search_identity
    tools.message = '不要把通勤35分钟设为硬限制；35分钟只是软偏好。按已确认条件说明理由，如果不能判断，就说清楚缺哪项证据。'
    before = deepcopy((tools.state, tools.observations))
    answer = source_bound_advice(tools, listing_ids=(row.listing_id,))
    assert answer and answer.travel_references
    bound = bind_execution_evidence(answer, tools)
    validate_answer(bound, tools)
    assert bound.listing_ids == (row.listing_id,)
    assert (tools.state, tools.observations) == before
    assert next(value for value in tools.state.values if value.field == F.COMMUTE_MAX_MINUTES).strength == PreferenceStrength.SOFT


@pytest.mark.parametrize('change', [
    'search_identity','partial','paused','source_task','hypothetical','unobserved',
    'foreign_listing','old_observation','source_catalog','failed_source','foreign_source_task',
    'missing_handle','route_expired','route_foreign_task','route_foreign_observation',
    'route_catalog','route_failed','route_unmeasured','missing_route','over_goal',
    'ineligible','user_pending','missing_budget','missing_party','no_catalog',
])
def test_unowned_unfinished_or_unqualified_evidence_cannot_become_personal_advice(change):
    tools,row,d=fixture();ids=(row.listing_id,)
    source=tools.observations['ads'];route=tools.observations['route']
    if change=='search_identity':tools.search_identity='stale'
    elif change=='partial':tools.search_is_partial=True
    elif change=='paused':tools.search_paused=True
    elif change=='source_task':tools.message='先列几条当前广告作例子，不判断是否适合我。'
    elif change=='hypothetical':tools.message='假设我说比较这套房子，你会怎么做？仅讨论，不搜索。'
    elif change=='unobserved':tools.observed_listing_ids.clear()
    elif change=='foreign_listing':ids=(uuid4(),)
    elif change=='old_observation':source['listings'][0]['observation_id']=str(uuid4())
    elif change=='source_catalog':source['catalog_revision']='old'
    elif change=='failed_source':source['status']='failed'
    elif change=='foreign_source_task':source['binding']['task_id']=str(uuid4())
    elif change=='missing_handle':tools.sources.pop('ads')
    elif change=='route_expired':route['route']['expires_at']='2000-01-01T00:00:00+00:00'
    elif change=='route_foreign_task':route['binding']['task_id']=str(uuid4())
    elif change=='route_foreign_observation':route['binding']['observation_id']=str(uuid4())
    elif change=='route_catalog':route['binding']['catalog_revision']='old'
    elif change=='route_failed':route['status']='failed'
    elif change=='route_unmeasured':route['measured_reference_route']=False
    elif change=='missing_route':tools.observations.pop('route')
    elif change=='over_goal':
        tools.state=tools.state.model_copy(update={'values':(*tools.state.values,
            preference(F.COMMUTE_MAX_MINUTES,20))})
        tools.search_identity=state_identity(tools.state)
        route['preference_identity']=tools.search_identity
        route['reference_goal_comparison']='over_reference_goal' 
    elif change in {'ineligible','user_pending'}:
        tools.decision=lambda _:d.model_copy(update={'eligibility':'excluded' if change=='ineligible' else 'needs_clarification'})
    elif change in {'missing_budget','missing_party'}:
        field=F.BUDGET_MAX_MONTHLY_SGD if change=='missing_budget' else F.HOUSEHOLD_OCCUPANTS
        tools.state=tools.state.model_copy(update={'values':tuple(v for v in tools.state.values if v.field!=field)})
        tools.search_identity=state_identity(tools.state)
        route['preference_identity']=tools.search_identity
    elif change=='no_catalog':tools.search_result=tools.search_result.model_copy(update={'projection':None})
    assert source_bound_advice(tools,listing_ids=ids) is None


@pytest.mark.parametrize('change',['price','room','listing','citation','intent','reference','route_plan','append'])
def test_canonical_exception_requires_entire_unchanged_fact_and_route_payload(change):
    tools,row,_=fixture();answer=source_bound_advice(tools,listing_ids=(row.listing_id,));assert answer
    if change=='price':answer=answer.model_copy(update={'reply':answer.reply.replace('S$980','S$1180')})
    elif change=='room':answer=answer.model_copy(update={'reply':answer.reply.replace('小房间：','普通房：')})
    elif change=='listing':answer=answer.model_copy(update={'listing_ids':(uuid4(),)})
    elif change=='citation':answer=answer.model_copy(update={'citations':('ads',)})
    elif change=='intent':answer=answer.model_copy(update={'intent':'recommend'})
    elif change=='reference':answer=answer.model_copy(update={'travel_references':()})
    elif change=='route_plan':answer=answer.model_copy(update={'route_plans':()})
    elif change=='append':answer=answer.model_copy(update={'reply':answer.reply+'普通房1180/月。'})
    assert not is_canonical_source_advice(answer,tools)


def test_unmeasured_ad_title_duration_never_inherits_verified_route_authority():
    tools,row,_=fixture();row.title='距离NUS车程10分钟的大普通房'
    answer=source_bound_advice(tools,listing_ids=(row.listing_id,));assert answer
    assert '10分钟' not in answer.reply
    validate_travel_answer(answer,tools,identity=tools.search_identity)


def test_wrong_other_room_offer_is_not_reselected_as_normalized_monthly_rent():
    tools,row,d=fixture();tools.decision=lambda _:d.model_copy(update={
        'comparable_monthly_total':Decimal(1180), 'offers':d.offers})
    assert source_bound_advice(tools,listing_ids=(row.listing_id,)) is None


def test_late_expiry_invalidates_canonical_reply_and_ordinary_travel_authority():
    tools,row,_=fixture();answer=source_bound_advice(tools,listing_ids=(row.listing_id,));assert answer
    tools.observations['route']['route']['expires_at']='2000-01-01T00:00:00+00:00'
    assert not is_canonical_source_advice(answer,tools)
    with pytest.raises(ValueError,match='EXPIRED'):
        validate_travel_answer(answer,tools,identity=tools.search_identity)


def test_numeric_route_tamper_is_rejected_by_unchanged_travel_validator():
    tools,row,_=fixture();answer=source_bound_advice(tools,listing_ids=(row.listing_id,));assert answer
    old=answer.travel_references[0]
    false_text=old.text.replace('30分钟','10分钟')
    reply=answer.reply[:old.reply_start]+false_text+answer.reply[old.reply_end:]
    false_ref=old.model_copy(update={'text':false_text,'minutes':10,
        'reply_end':old.reply_start+len(false_text)})
    changed=answer.model_copy(update={'reply':reply,'travel_references':(false_ref,)})
    assert not is_canonical_source_advice(changed,tools)
    with pytest.raises(ValueError,match='DURATION_MISMATCH'):
        validate_travel_answer(changed,tools,identity=tools.search_identity)


def test_canonical_personal_advice_passes_actual_binding_and_final_validation():
    from api.services.conversation_agent import bind_execution_evidence, validate_answer

    tools,row,_=fixture()
    answer=source_bound_advice(tools,listing_ids=(row.listing_id,))
    assert answer is not None
    bound=bind_execution_evidence(answer,tools)
    assert is_canonical_source_advice(bound,tools)
    validate_answer(bound,tools)


def test_subset_omits_wrong_party_quote_without_discovering_or_substituting_ids():
    from api.services.rental_advice_delivery import source_bound_advice_subset

    tools,one,good=fixture()
    other,two,bad=fixture(party=1,quote='两个人住1200一个月',
        offer_quote='两个人住1200一个月',amount=1200,offer_party=2)
    tools.search_result=tools.search_result.model_copy(update={'listings':(one,two),'total':2})
    tools.observed_listing_ids.add(two.listing_id)
    decisions={one.listing_id:good,two.listing_id:bad}
    tools.decision=lambda row:decisions[row.listing_id]
    for handle in ('ads','route'):
        key='other-'+handle
        tools.observations[key]=other.observations[handle]
        tools.sources[key]=other.sources[handle]
        tools.source_listing_ids[key]=other.source_listing_ids[handle]
        tools.observations[key]['binding']['task_id']=str(tools.task_id)
        if handle=='route':tools.observations[key]['preference_identity']=tools.search_identity
    before=deepcopy(tools.observations)
    answer,omitted=source_bound_advice_subset(tools,listing_ids=(one.listing_id,two.listing_id))
    assert answer is not None and answer.listing_ids==(one.listing_id,)
    assert omitted==(two.listing_id,)
    assert '1200' not in answer.reply and '不能说它最近或最好' in answer.reply
    assert is_canonical_source_advice(answer,tools)
    assert tools.observations==before
    assert set(answer.listing_ids)|set(omitted)=={one.listing_id,two.listing_id}


def same_address_restricted_neighbor(tools, row, decision):
    """Two ads at one address remain distinct sources and eligibility decisions."""
    neighbor = row.model_copy(update={
        'listing_id': uuid4(), 'observation_id': uuid4(),
        'title': 'Only female tenants at this address', 'description': '仅限女生',
    })
    excluded = decision.model_copy(update={
        'listing_id': str(neighbor.listing_id),
        'observation_id': str(neighbor.observation_id), 'eligibility': 'excluded',
        'automatic_route': 'excluded_known_conflict',
    })
    tools.search_result = tools.search_result.model_copy(update={
        'total': 2, 'listings': (row, neighbor),
    })
    tools.decision = lambda item: decision if item.listing_id == row.listing_id else excluded
    return neighbor


def test_canonical_selected_ad_is_not_rejected_for_excluded_ad_at_same_address():
    from api.services.rental_progressive_gate import validate_personalized_selection

    tools, row, decision = fixture()
    neighbor = same_address_restricted_neighbor(tools, row, decision)
    answer = source_bound_advice(tools, listing_ids=(row.listing_id,))
    assert answer is not None and row.address in answer.reply
    assert neighbor.listing_id not in answer.listing_ids
    assert is_canonical_source_advice(answer, tools)
    validate_personalized_selection(answer, tools)


def test_same_address_canonical_exception_cannot_authorize_arbitrary_prose():
    from api.services.rental_progressive_gate import validate_personalized_selection

    tools, row, decision = fixture()
    neighbor = same_address_restricted_neighbor(tools, row, decision)
    answer = source_bound_advice(tools, listing_ids=(row.listing_id,))
    assert answer is not None
    tampered = answer.model_copy(update={
        'reply': answer.reply + '\n' + neighbor.title + ' is also a good room for you.',
    })
    assert not is_canonical_source_advice(tampered, tools)
    with pytest.raises(ValueError, match='UNBOUND_SOURCE_CLAIM'):
        validate_personalized_selection(tampered, tools)


def test_repeated_gender_tags_cannot_hide_owner_visitors_or_pets_rules():
    from api.domain.rental_decision import RentalCondition
    tools,row,d=fixture(quote='小房980/月，限一人；只限女生；Female only；限一位女生；不可以煮；与屋主同住；禁止访客；不能带宠物。')
    conditions=tuple(RentalCondition(topic=topic,outcome='pass',field='description',quote=quote,
        reference=f'observation:{row.observation_id}:description',
        span=(row.description.index(quote),row.description.index(quote)+len(quote))) for topic,quote in [
            ('occupant_gender','只限女生'),('occupant_gender','Female only'),
            ('occupant_gender','限一位女生'),('cooking','不可以煮'),
            ('landlord_resident','与屋主同住'),('visitors','禁止访客'),('pets','不能带宠物')])
    tools.decision=lambda _:d.model_copy(update={'conditions':conditions})
    answer=source_bound_advice(tools,listing_ids=(row.listing_id,))
    assert answer is not None
    for quote in ['只限女生','不可以煮','与屋主同住','禁止访客','不能带宠物']:
        assert quote in answer.reply
    assert 'Female only' not in answer.reply and '限一位女生' not in answer.reply
    assert is_canonical_source_advice(answer,tools)


def test_real_clearance_preserves_neutral_source_rules_without_minting_predicate_fit():
    from api.domain.rental_decision import decision_evidence
    from api.services.conversation_agent import validate_answer

    text = '小房980/月，限一人；只限女生；Female only；限一位女生；不可以煮；与屋主同住；禁止访客；不能带宠物。'
    tools, row, _ = fixture(quote=text)
    reports = ('我没有宠物。不带访客。不需要做饭。可以接受与屋主同住。我是女生。',)
    decision = decision_evidence(row, tools.state, reports=reports)
    assert decision.eligibility == 'eligible'
    cleared = [condition for condition in decision.conditions
        if condition.topic in {'cooking', 'landlord_resident', 'visitors'}]
    assert len(cleared) == 3 and all(condition.result_basis == 'eligibility_clearance' for condition in cleared)
    before = decision.model_dump_json()
    tools.decision = lambda _: decision
    answer = source_bound_advice(tools, listing_ids=(row.listing_id,))
    assert answer is not None
    for quote in ('只限女生', '不可以煮', '与屋主同住', '禁止访客', '不能带宠物'):
        assert quote in answer.reply
    assert 'Female only' not in answer.reply and '限一位女生' not in answer.reply
    intro = answer.reply.split('房源信息：')[0]
    assert '对应你' not in intro and '可以做饭' not in intro and '无屋主同住' not in intro
    assert '具体房间适用范围尚待核实' in answer.reply
    validate_answer(answer, tools)
    assert is_canonical_source_advice(answer, tools)
    assert decision.model_dump_json() == before

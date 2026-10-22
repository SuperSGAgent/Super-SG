"""Actual published facts, screening, stored strength and display must agree."""
from uuid import uuid4

from sqlalchemy.orm import Session
from test_owner_listing_postgres import case as owner_case_fixture
from test_owner_listing_postgres import engine as owner_engine_fixture
from test_owner_listing_postgres import publish, request_for
from test_semantic_consistency import _apply_fallback

from api.domain.preferences import PreferenceField as F
from api.domain.preferences import PreferenceState
from api.domain.rental_advisor import requirement_summary
from api.services.rental_preferences import project_constraints
from api.services.rental_search import search_request_for_preferences
from api.services.search import search_listings

engine=owner_engine_fixture
owned_case=owner_case_fixture


def test_soft_utility_preference_does_not_exclude_false_or_unknown_but_hard_does(owned_case):
    case=owned_case
    listings={}
    for value in (True,False,None):
        listings[value]=publish(case,request_for(case,address=f'{uuid4().hex[:9]} Example Road',rental_mode='shared',utilities_included=value)).listing_id
    soft=_apply_fallback(PreferenceState(),'最好包水电','soft')
    hard=_apply_fallback(PreferenceState(),'必须包水电','hard')
    assert next(v.strength for v in soft.values if v.field==F.UTILITIES_INCLUDED_REQUIRED)=='soft'
    assert '优先考虑' in requirement_summary(soft,message='中文')
    assert '必须' not in requirement_summary(soft,message='中文')
    assert '必须满足' in requirement_summary(hard,message='中文')
    assert '优先考虑' in project_constraints(soft)[0]['value']
    soft_request=search_request_for_preferences(soft)
    hard_request=search_request_for_preferences(hard)
    assert soft_request.criteria[0].kind=='SOFT' and hard_request.criteria[0].kind=='HARD'
    with Session(case.engine) as session:
        soft_rows={r.listing_id:r for r in search_listings(session,soft_request).listings}
        hard_rows={r.listing_id:r for r in search_listings(session,hard_request).listings}
    assert set(listings.values())<=set(soft_rows)
    assert listings[True] in hard_rows
    assert listings[False] not in hard_rows
    if listings[None] in hard_rows:
        assert hard_rows[listings[None]].eligibility.value!='eligible'


def test_landlord_refusal_is_screened_as_false_not_an_unknown_question(owned_case):
    case=owned_case
    absent=publish(case,request_for(case,address=f'{uuid4().hex[:9]} Example Road',rental_mode='shared',landlord_resident=False)).listing_id
    present=publish(case,request_for(case,address=f'{uuid4().hex[:9]} Example Road',rental_mode='shared',landlord_resident=True)).listing_id
    state=_apply_fallback(PreferenceState(),'不想跟房东一起住','m')
    request=search_request_for_preferences(state)
    assert request.criteria[0].type=='landlord_resident' and request.criteria[0].target is False
    assert not state.pending_clarifications
    with Session(case.engine) as session:
        rows={r.listing_id:r for r in search_listings(session,request).listings}
    assert absent in rows and present not in rows


def test_relaxing_bathroom_changes_executed_search_without_relaxing_cooking(owned_case):
    from api.domain.preferences import (
        PreferenceOperation,
        PreferencePatch,
        apply_preference_patch,
    )
    from api.services.rental_extraction import (
        RentalPatchModelOutput,
        recover_model_preferences,
    )
    case = owned_case
    listings = {}
    for bathroom in (True, False, None):
        listings[bathroom] = publish(case, request_for(case, address=f'{uuid4().hex[:9]} Example Road', rental_mode='shared', private_bathroom=bathroom, cooking_allowed=True)).listing_id
    forbidden = publish(case, request_for(case, address=f'{uuid4().hex[:9]} Example Road', rental_mode='shared', private_bathroom=False, cooking_allowed=False)).listing_id
    hard = _apply_fallback(PreferenceState(), '必须独卫，必须可以做饭', 'first')
    quote = '独立卫生间不用强求了，但还是必须可以做饭'
    output, _ = recover_model_preferences(RentalPatchModelOutput(reply='ok', patch=PreferencePatch(base_revision=hard.revision, operations=(PreferenceOperation(op='set', field=F.PRIVATE_BATHROOM_REQUIRED, value=False, strength='hard', source_message_id='next', evidence_text='独立卫生间不用强求了'),))), state=hard, message=quote, client_message_id='next')
    relaxed = apply_preference_patch(hard, output.patch, client_message_id='next', user_message=quote, proposed_profile=output.profile).state
    assert not relaxed.pending_clarifications
    hard_request, relaxed_request = (search_request_for_preferences(s) for s in (hard, relaxed))
    assert any(c.type == 'private_bathroom' for c in hard_request.criteria)
    assert not any(c.type == 'private_bathroom' for c in relaxed_request.criteria)
    assert any(c.type == 'cooking_allowed' and c.kind == 'HARD' for c in relaxed_request.criteria)
    with Session(case.engine) as session:
        old = {r.listing_id for r in search_listings(session, hard_request).listings}
        new = {r.listing_id for r in search_listings(session, relaxed_request).listings}
    assert listings[True] in old and listings[False] not in old
    assert set(listings.values()) <= new and forbidden not in new


def test_target_rent_changes_soft_match_not_ceiling_eligibility(owned_case):
    case = owned_case
    listings = {price: publish(case, request_for(case, address=f'{uuid4().hex[:9]} Budget Road',
        rental_mode='shared', monthly_rent_sgd=str(price), description='Monthly rent per month')).listing_id
        for price in (1400, 1600, 1800)}
    state = _apply_fallback(PreferenceState(), '月租最好1500左右，最多不超过1700', 'm')
    request = search_request_for_preferences(state)
    with Session(case.engine) as session:
        rows = {r.listing_id: r for r in search_listings(session, request).listings}
    assert listings[1400] in rows and listings[1600] in rows
    assert listings[1800] not in rows
    for price, expected in [(1400, 'SOFT_MATCH'), (1600, 'SOFT_MISS')]:
        decision = next(d for d in rows[listings[price]].screening.decisions
            if d.criterion_id == 'preference:budget_target')
        assert decision.status.value == expected


def test_whole_unit_uses_capacity_not_room_only_double_occupant_permission(owned_case):
    from api.domain.advisor_ranking import rank_search_result
    from api.domain.preferences import (
        PreferenceOperation,
        PreferencePatch,
        apply_preference_patch,
    )
    from api.services.rental_extraction import (
        RentalPatchModelOutput,
        recover_model_preferences,
    )
    case=owned_case
    ids={n:publish(case,request_for(case,address=f'{uuid4().hex[:9]} Capacity Road',
        rental_mode='whole_unit',max_occupants=n,bedrooms=1,two_occupants_allowed=None,
        monthly_rent_sgd='2500',description='Monthly rent per month')).listing_id for n in (1,2)}
    text='我们两人整租一房，最多3000'
    output,_=recover_model_preferences(RentalPatchModelOutput(reply='ok',patch=PreferencePatch(base_revision=0,operations=(
        PreferenceOperation(op='set',field=F.TWO_OCCUPANTS_REQUIRED,value=True,strength='hard',source_message_id='m',evidence_text='我们两人整租一房'),))),state=PreferenceState(),message=text,client_message_id='m')
    state=apply_preference_patch(PreferenceState(),output.patch,client_message_id='m',user_message=text,proposed_profile=output.profile).state
    request=search_request_for_preferences(state)
    with Session(case.engine) as session:
        result=rank_search_result(state,search_listings(session,request))
    rows={r.listing_id:r for r in result.listings}
    assert ids[1] not in rows and ids[2] in rows
    assert rows[ids[2]].eligibility.value=='eligible'
    assert rows[ids[2]].advisor_group=='primary'


def test_old_closed_cooking_alias_and_canonical_boolean_share_one_physical_rule(owned_case):
    from api.domain.advisor_ranking import rank_search_result
    from api.domain.preferences import PreferenceValue
    case=owned_case
    ids={allowed:publish(case,request_for(case,address=f'{uuid4().hex[:9]} Cooking Road',
        rental_mode='whole_unit',cooking_allowed=allowed,monthly_rent_sgd='2500',description='Monthly rent per month')).listing_id for allowed in (True,False)}
    state=PreferenceState(values=(
        PreferenceValue(field=F.RENTAL_MODE,value='whole_unit',strength='hard',source_message_id='old',evidence_text='整租'),
        PreferenceValue(field=F.POLICY_COOKING,value='allowed',strength='hard',source_message_id='old',evidence_text='必须可以做饭'),
        PreferenceValue(field=F.COOKING_REQUIRED,value=True,strength='hard',source_message_id='old',evidence_text='必须可以做饭'),))
    request=search_request_for_preferences(state)
    assert sum(c.type=='cooking_allowed' for c in request.criteria)==1
    with Session(case.engine) as session:
        result=rank_search_result(state,search_listings(session,request))
    rows={r.listing_id:r for r in result.listings}
    assert ids[True] in rows and ids[False] not in rows
    assert rows[ids[True]].advisor_group=='primary'


def test_lowered_hard_bedroom_floor_excludes_one_bedroom_units(owned_case):
    from api.domain.preferences import (
        PreferenceOperation,
        PreferencePatch,
        apply_preference_patch,
    )
    from api.services.rental_extraction import (
        RentalPatchModelOutput,
        recover_model_preferences,
    )
    case=owned_case
    ids={n:publish(case,request_for(case,address=f'{uuid4().hex[:9]} Bedroom Road',
        rental_mode='whole_unit',bedrooms=n,monthly_rent_sgd='3000',description='Monthly rent per month')).listing_id for n in (1,2,3)}
    prior=_apply_fallback(PreferenceState(),'整租三房，最多5000','first')
    message='两房也能接受'
    repaired,_=recover_model_preferences(RentalPatchModelOutput(reply='ok',patch=PreferencePatch(base_revision=prior.revision,operations=(
        PreferenceOperation(op='set',field=F.BEDROOMS_MINIMUM,value=2,strength='soft',source_message_id='m',evidence_text=message),))),state=prior,message=message,client_message_id='m')
    state=apply_preference_patch(prior,repaired.patch,client_message_id='m',user_message=message,proposed_profile=repaired.profile).state
    with Session(case.engine) as session:
        rows={r.listing_id for r in search_listings(session,search_request_for_preferences(state)).listings}
    assert ids[1] not in rows and {ids[2],ids[3]} <= rows


def test_bill_indifference_includes_paid_and_unknown_utilities(owned_case):
    case = owned_case
    listings = {v:publish(case,request_for(case,address=f'{uuid4().hex[:9]} Example Road',rental_mode='shared',utilities_included=v)).listing_id for v in (True,False,None)}
    state = _apply_fallback(PreferenceState(),'水电网包或者不包都可以','indifferent')
    request = search_request_for_preferences(state)
    assert not any(c.type == 'utilities_included' for c in request.criteria)
    with Session(case.engine) as session:
        rows = {r.listing_id for r in search_listings(session,request).listings}
    assert set(listings.values()) <= rows

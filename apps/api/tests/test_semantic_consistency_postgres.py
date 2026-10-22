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

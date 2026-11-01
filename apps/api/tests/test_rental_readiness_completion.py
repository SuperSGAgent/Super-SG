from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_dynamic_places import point

from api.domain.conversation_agent import AgentStep, ConversationContext
from api.domain.preferences import PreferenceState
from api.domain.rental_need_changes import RentalNeedChanges
from api.domain.rental_readiness import explicit_ad_browsing, rental_readiness
from api.services.conversation_tools import ConversationTools
from api.services.dynamic_places import DynamicPlaceLookup, compatible_expansion
from api.services.rental_completion import blocked_answer, completion_gap, intake_answer


def tools(*, party=True):
    message = "我一个人，预算1200，在NUS医学院上学"
    t = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id="intake")
    t.execute(RentalNeedChanges(budget_ceiling_sgd=1200,
        **({"occupants": 1} if party else {})).to_action(message))
    return t


def test_budget_alone_does_not_authorize_personalized_display():
    t = tools(party=False)
    p = rental_readiness(t.state, t.message)
    assert not p.ready and p.missing_fields[0].value == "household.occupants"
    a = intake_answer(t)
    assert a.intent == "ask" and "几个人" in a.reply and not a.listing_ids


@pytest.mark.parametrize("message", ["有合适的房源吗", "预算1200", "不要只给广告，我要合适的房源"])
def test_suitability_request_is_not_browse_consent(message):
    assert not explicit_ad_browsing(message)


@pytest.mark.parametrize("message", ["先看看广告", "预算未定，先看几个房源", "just browse"])
def test_explicit_browsing_is_separate_from_a_preview_label(message):
    assert explicit_ad_browsing(message)


def test_no_exact_building_or_all_preferences_required():
    t = tools()
    assert rental_readiness(t.state).ready
    assert len(t.state.values) == 2


def test_personalized_preview_cannot_bypass_unresolved_destination_or_unattempted_route():
    t = tools()
    t.execute(RentalNeedChanges(school="NUS医学院").to_action(t.message, prior_state=t.state))
    a = AgentStep(action="answer", intent="preview", reply="有合适的", listing_ids=(uuid4(),))
    assert completion_gap(a, t) == "RENTAL.DESTINATION_UNRESOLVED"
    t.search_locality = SimpleNamespace(reference_address="provider address")
    assert completion_gap(a, t) == "RENTAL.SELECTED_COMMUTE_NOT_ATTEMPTED"
    t.search_is_partial = True
    assert completion_gap(a, t) is None  # Owned old-source consultation, not discovery.


def test_blocked_response_never_pushes_unmeasured_houses_or_claims_empty_stock():
    t = tools()
    a = blocked_answer(t, "RENTAL.DESTINATION_UNRESOLVED")
    assert not a.listing_ids and "不代表没有房源" in a.reply
    assert "不需要具体楼栋" in a.reply


@pytest.mark.parametrize("raw,expanded,expected", [
    ("NUS医学院", "NUS Yong Loo Lin School of Medicine", True),
    ("国大工学院", "NUS College of Design and Engineering", True),
    ("NUS医学院", "NUS School of Computing", False),
    ("NUS医学院", "SMU School of Medicine", False),
    ("NUS医学院", "Orchard MRT", False),
    ("NUS 21 Lower Kent Ridge Road", "NUS School of Medicine", False),
])
def test_bilingual_proposal_retains_institution_and_child(raw, expanded, expected):
    assert compatible_expansion(raw, expanded) is expected


def test_full_name_reaches_provider_with_parent_fence_instead_of_silent_rejection():
    from api.domain.campus_references import NUS_QUERY
    calls = []
    good = point("YONG LOO LIN SCHOOL OF MEDICINE")
    def resolve(q):
        calls.append(q)
        if q in ("Yong Loo Lin School of Medicine", NUS_QUERY):
            return good
        return good.model_copy(update={"latitude": None, "longitude": None,
            "standardized_address": None, "precision": "unresolved", "candidates": []})
    lookup = DynamicPlaceLookup(SimpleNamespace(resolve=resolve), ("NUS Yong Loo Lin School of Medicine",))
    r = lookup.resolve("NUS医学院")
    assert r.latitude is not None
    assert calls == ["NUS医学院", "Yong Loo Lin School of Medicine", NUS_QUERY]
    assert r.query_text == "NUS医学院" and not lookup.rejected_alternatives
    assert len(lookup.attempts) <= 4


def test_translated_child_cannot_escape_independent_parent_geography():
    from api.domain.campus_references import NUS_QUERY
    good = point("YONG LOO LIN SCHOOL OF MEDICINE")
    def resolve(q):
        return good.model_copy(update={"latitude": 1.45}) if q == NUS_QUERY else good
    original_resolve = resolve
    def fenced(q):
        if q == "NUS医学院":
            return good.model_copy(update={"latitude": None, "longitude": None, "standardized_address": None, "precision": "unresolved", "candidates": []})
        return original_resolve(q)
    result = DynamicPlaceLookup(SimpleNamespace(resolve=fenced),
        ("NUS Yong Loo Lin School of Medicine",)).resolve("NUS医学院")
    assert result.latitude is None


def test_child_retains_parent_coarse_discovery_without_changing_actual_endpoint():
    from api.domain.search import ListingSearchRequest
    from api.services.search_locality import default_locality
    r = default_locality(ListingSearchRequest(destination_anchors=('NUS医学院',)))
    assert 'queenstown' in r.terms and r.anchor == 'NUS医学院'
    assert r.reference_address is None and r.latitude is None


def test_auth_failure_stops_shared_batch_without_claiming_other_candidates_were_checked():
    from api.services.commute_comparison import compare_candidates
    rows=[SimpleNamespace(listing_id=uuid4(),observation_id=uuid4()) for _ in range(4)]
    attempted=[]
    def check(row):
        attempted.append(row.listing_id)
        return {'status':'unavailable','reason':'ROUTE.PROVIDER_AUTHENTICATION_FAILED',
            'listing':{'listing_id':str(row.listing_id)}}
    result=compare_candidates(rows,check)
    assert attempted==[rows[0].listing_id]
    assert result['blocked_reason']=='ROUTE.PROVIDER_AUTHENTICATION_FAILED'
    assert result['coverage']['unexamined_after_batch']==3 and not result['continuation']['available']
    assert not result['coverage']['measured_ids']


def test_existing_ad_browsing_is_not_a_budget_question_or_suitability_request():
    assert explicit_ad_browsing('先看看现有广告，预算和人数暂时没定，不用当成适合我的推荐')
    assert not explicit_ad_browsing('预算1200，先看看房源，有合适的吗')


def test_registered_lookup_preserves_specific_faculty_and_reuses_exact_provider_query():
    from api.domain.campus_references import SMU_ACCOUNTANCY_QUERY
    calls=[];good=point('SINGAPORE MANAGEMENT UNIVERSITY (SCHOOL OF ACCOUNTANCY)')
    lookup=DynamicPlaceLookup(SimpleNamespace(resolve=lambda q:calls.append(q) or good))
    result=lookup.resolve('SMU会计学院')
    assert calls==[SMU_ACCOUNTANCY_QUERY]
    assert result.query_text=='SMU会计学院' and result.latitude is not None


def test_lookup_alias_may_advance_same_faculty_but_not_a_different_building():
    from test_rental_constraint_fidelity import preference

    from api.services.rental_completion import destination_lookup_applies
    state=PreferenceState(values=(preference('destination.school','SMU会计学院'),))
    assert destination_lookup_applies(state,'SMU School of Accountancy')
    assert not destination_lookup_applies(state,'SMU行政楼')


def test_new_options_keeps_undisplayed_nearby_cards_before_new_remote_ads():
    from test_candidate_pool import fixture_pool
    from test_rental_constraint_fidelity import preference

    from api.domain.candidate_discovery import (
        ComparisonHistory,
        DiscoveryHistory,
        discovery_identity,
    )
    from api.domain.preference_identity import state_identity
    from api.services.candidate_pool import (
        comparison_ids,
        previously_detailed_ids,
        shortlist_rows,
    )
    t,rows=fixture_pool(8)
    t.state=PreferenceState(values=(preference('destination.school','NUS'),))
    t.search_identity=state_identity(t.state)
    t.discovery_advance=True;t.context_reset=False
    t.search_result.projection=SimpleNamespace(catalog_revision='catalog')
    t.baseline_listing_ids=(rows[0].listing_id,)
    for r in rows[:3]:r.match_reasons=(SimpleNamespace(code='DESTINATION_REFERENCE_NEARBY'),)
    # All three near records appeared in an internal page, only row0 was shown.
    t.discovery_history=(DiscoveryHistory(preference_identity=discovery_identity(t.state),catalog_revision='catalog',detailed_listing_ids=tuple(r.listing_id for r in rows[:3])),)
    t.comparison_history=(ComparisonHistory(preference_identity=state_identity(t.state),catalog_revision='catalog',listing_ids=(rows[1].listing_id,)),)
    assert str(rows[1].listing_id) in previously_detailed_ids(t)
    selected=shortlist_rows(t)
    assert selected[0] in rows[1:3] and rows[0] not in selected
    checked=comparison_ids(SimpleNamespace(listing_ids=()),t)
    assert rows[1].listing_id in checked[:2] and rows[2].listing_id in checked[:2]


def test_unknown_billing_does_not_prioritize_recorded_over_cap_prices_over_nearby_lower_quotes():
    from decimal import Decimal

    from test_candidate_pool import fixture_pool
    from test_rental_constraint_fidelity import preference

    from api.domain.rental_decision import AdvertisedPriceField
    from api.domain.room_quality import recorded_budget_risk
    from api.services.candidate_pool import shortlist_rows
    t,rows=fixture_pool(4)
    t.state=PreferenceState(values=(preference('destination.school','NUS'),preference('budget.max_monthly_sgd',1280)))
    for r,amount in zip(rows,[1400,900,1100,650],strict=True):
        r.monthly_rent_sgd=None
        r.description=f"广告报价{amount}，计价周期未说明。"
        r.match_reasons=(SimpleNamespace(code='DESTINATION_REFERENCE_NEARBY'),)
        r.advertised_price_fields=(AdvertisedPriceField(field='monthly_rent_sgd',amount=Decimal(amount),status='PRESENT',reference='observation:quoted'),)
    assert recorded_budget_risk(rows[0],t.state)
    assert not recorded_budget_risk(rows[1],t.state)
    result=shortlist_rows(t)
    assert result[-1]==rows[0] and result[0]==rows[1]
    assert all(r.monthly_rent_sgd is None for r in result)  # No budget-fit fact was invented.


def test_verified_bilingual_faculty_can_advance_original_goal_not_a_sibling():
    from test_rental_constraint_fidelity import preference

    from api.services.rental_completion import destination_lookup_applies
    state=PreferenceState(values=(preference('destination.school','国大工学院'),))
    assert destination_lookup_applies(state,'NUS College of Design and Engineering')
    assert not destination_lookup_applies(state,'NUS Yong Loo Lin School of Medicine')


def test_request_local_auth_failfast_still_counts_the_one_real_provider_call():
    from api.commute.providers import RouteProviderAuthenticationError
    from api.services.commute_comparison import MemoProvider
    actual=[]
    def failed(q):actual.append(q);raise RouteProviderAuthenticationError()
    p=MemoProvider(SimpleNamespace(calculate=failed),'calculate')
    q=SimpleNamespace(model_dump_json=lambda:'query')
    for _ in range(2):
        with pytest.raises(RouteProviderAuthenticationError):p.calculate(q)
    assert len(actual)==1 and p.provider_calls==1 and not p.cache

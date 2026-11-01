"""Frozen v9 F01–F10 scheduler/deadline counterexamples; no live providers.

Gold97bb85b4... predates implementation. These checks do NOT prove a hard15s
wall bound for DB pool acquisition; that explicit remaining blocker is retained.
"""
import asyncio
from time import monotonic
from types import SimpleNamespace

import httpx
import pytest

from api.commute.providers import RouteProviderAuthenticationError
from api.services.commute_comparison import compare_candidates
from api.services.comparison_deadline import (
    ComparisonCancelled,
    ComparisonDeadline,
    ComparisonStopped,
    checkpoint,
    comparison_scope,
    current_deadline,
    provider_get,
    request_timeout,
)


class Clock:
    value = 0.0
    def __call__(self):return self.value


def candidates():return [SimpleNamespace(listing_id=k, observation_id='obs'+k) for k in 'ABCD']


def observation(row, minutes):
    return {'status':'succeeded','listing':{'listing_id':row.listing_id},
        'measured_reference_route':True,'route':{'comparison':{'mean_minutes':minutes}}}


def test_fourth_nearest_primary_precedes_all_optional_refinement():
    clock=Clock();order=[];costs=dict(zip('ABCD',[1,2,2,1]));minutes=dict(zip('ABCD',[22,61,40,9]))
    def primary(row):
        order.append(row.listing_id+'.primary');clock.value+=costs[row.listing_id]
        return observation(row,minutes[row.listing_id])
    def optional(row):
        if row.listing_id in 'BC':
            order.append(row.listing_id+'.optional');clock.value+=2
            return observation(row,5 if row.listing_id=='B' else 35)
    with comparison_scope(ComparisonDeadline(15,clock=clock)):
        result=compare_candidates(candidates(),primary,seconds=15,clock=clock,refine=optional)
    assert order==['A.primary','B.primary','C.primary','D.primary','B.optional','C.optional']
    assert clock.value==10 and result['coverage']['complete']
    assert result['ranked_reference_ids'][:2]==['B','D']
    assert len(result['route_observations'])==4 # not six station-children
    assert result['coverage']['attempted_ids']==list('ABCD')
    assert current_deadline() is None


def test_original_depthfirst_counterexample_really_starves_fourth():
    clock=Clock()
    def old(row):
        clock.value+=dict(zip('ABCD',[1,4,4,1]))[row.listing_id]
        return observation(row,22)
    result=compare_candidates(candidates(),old,seconds=15,clock=clock)
    assert result['coverage']['attempted_ids']==list('ABC')
    assert result['coverage']['unexamined_after_batch']==1


def test_slow_late_primary_is_not_admitted_or_followed_by_more_work():
    clock=Clock();called=[]
    def slow(row):
        called.append(row.listing_id);clock.value=16
        return observation(row,1)
    with comparison_scope(ComparisonDeadline(15,clock=clock)):
        result=compare_candidates(candidates(),slow,seconds=15,clock=clock,refine=lambda r:pytest.fail('refined after expiry'))
    assert called==['A']
    assert result['blocked_reason']=='ROUTE.COMPARISON_DEADLINE'
    assert result['coverage']['measured_ids']==[] and result['coverage']['attempted_ids']==['A']
    assert not result['coverage']['complete']


@pytest.mark.parametrize('cancel_after',[0,1])
def test_cancel_stops_dispatch_and_rejects_inflight_result(cancel_after):
    called=[]
    def check(row):called.append(row.listing_id);return observation(row,1)
    deadline=ComparisonDeadline(monotonic()+15,control=lambda:len(called)<cancel_after)
    with comparison_scope(deadline):
        result=compare_candidates(candidates(),check,refine=lambda r:pytest.fail('unexpected refinement'))
    assert len(called)==cancel_after
    assert result['coverage']['attempted_ids']==(['A'] if cancel_after else [])
    assert result['blocked_reason']=='ROUTE.COMPARISON_CANCELLED'
    assert result['coverage']['measured_ids']==[]


def test_first_true_auth_failure_stops_whole_batch_without_retry():
    called=[]
    def check(row):called.append(row.listing_id);raise RouteProviderAuthenticationError
    result=compare_candidates(candidates(),check,refine=lambda r:pytest.fail('auth refinement'))
    assert called==['A'] and result['blocked_reason']=='ROUTE.PROVIDER_AUTHENTICATION_FAILED'


def test_refinement_deadline_keeps_real_primary_and_never_replaces_it_with_late_route():
    clock=Clock()
    def refine(row):clock.value=16;return observation(row,1)
    with comparison_scope(ComparisonDeadline(15,clock=clock)):
        result=compare_candidates(candidates(),lambda row:observation(row,22),seconds=15,clock=clock,refine=refine)
    assert [r['reference_minutes'] for r in result['route_observations']]==[22]*4
    assert result['blocked_reason']=='ROUTE.COMPARISON_DEADLINE'


def test_absolute_deadline_and_timeout_only_shrink_and_scope_is_restored():
    clock=Clock()
    with comparison_scope(ComparisonDeadline(15,clock=clock)):
        assert request_timeout(3)==3
        clock.value=13;assert request_timeout(3)==1
        clock.value=15
        with pytest.raises(ComparisonStopped):checkpoint()
    assert request_timeout(3)==3
    with comparison_scope(ComparisonDeadline(15,control=lambda:False,clock=Clock())), pytest.raises(ComparisonCancelled):
        checkpoint()


def test_compare_http_total_deadline_really_cancels_waiting_io(monkeypatch):
    cancelled=[];started=[]
    async def handler(request):
        started.append(True)
        try:await asyncio.sleep(10)
        finally:cancelled.append(True)
        return httpx.Response(200,json={})
    original=httpx.AsyncClient
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kw:original(transport=httpx.MockTransport(handler),**kw))
    begin=monotonic()
    with comparison_scope(ComparisonDeadline(begin+1.04)), pytest.raises(ComparisonStopped):
        provider_get('https://no-network.invalid',timeout=3)
    assert started==[True] and cancelled==[True]
    assert monotonic()-begin<0.5


def test_compare_http_control_cancel_closes_actual_pending_request(monkeypatch):
    started=[];finished=[]
    async def handler(request):
        started.append(True)
        try:await asyncio.sleep(10)
        finally:finished.append(True)
        return httpx.Response(200)
    original=httpx.AsyncClient
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kw:original(transport=httpx.MockTransport(handler),**kw))
    with comparison_scope(ComparisonDeadline(monotonic()+2,control=lambda:not started)), pytest.raises(ComparisonCancelled):
        provider_get('https://no-network.invalid',timeout=3)
    assert finished==[True]


def test_unscoped_transport_still_uses_original_sync_path(monkeypatch):
    seen=[];expected=object()
    monkeypatch.setattr(httpx,'get',lambda *a,**kw:seen.append(kw['timeout']) or expected)
    assert provider_get('https://no-network.invalid',timeout=3) is expected
    assert seen==[3]


@pytest.mark.parametrize("comparison_tracking", [False, True])
def test_first_address_auth_failure_stops_other_homes_and_origin_fallback(comparison_tracking):
    from api.domain.reference_points import ReferencePoint
    from api.enrichment.providers import AddressProviderAuthenticationError
    from api.services.reference_commutes import resolve_origin_reference
    calls=[]
    def resolve(query):calls.append(query);raise AddressProviderAuthenticationError
    points=tuple(ReferencePoint(k,k,'advertised_address','title') for k in ('first','second'))
    with pytest.raises(AddressProviderAuthenticationError):
        resolve_origin_reference(points,SimpleNamespace(resolve=resolve),
            attempted_queries=set() if comparison_tracking else None)
    assert calls==['first']
    called=[]
    def check(row):called.append(row.listing_id);raise AddressProviderAuthenticationError
    result=compare_candidates(candidates(),check,refine=lambda row:pytest.fail('after auth'))
    assert called==['A'] and result['blocked_reason']=='ENRICHMENT.ADDRESS_AUTHENTICATION_FAILED'


def test_fourth_nearest_without_refinement_is_not_hidden_by_requested_two_bound():
    clock=Clock()
    def primary(row):
        clock.value+=dict(zip('ABCD',[1,2,2,1]))[row.listing_id]
        return observation(row,dict(zip('ABCD',[22,61,40,9]))[row.listing_id])
    with comparison_scope(ComparisonDeadline(15,clock=clock)):
        result=compare_candidates(candidates(),primary,seconds=15,clock=clock,refine=lambda row:None)
    assert result['coverage']['measured_ids']==list('ABCD')
    assert result['ranked_reference_ids'][:2]==['D','A'] and clock.value==6


def test_primary_origin_resolution_fallback_remains_bounded_source_linked_not_refinement():
    from api.domain.reference_points import ReferencePoint
    from api.enrichment.domain import AddressResolution
    from api.services.reference_commutes import resolve_origin_reference
    called=[]
    def resolve(query):
        called.append(query)
        return AddressResolution(query_text=query,provider='onemap',provider_version='common-elastic-v2',
            precision='building' if query=='second' else 'unresolved',ambiguous=False,
            standardized_address='second' if query=='second' else None,
            latitude=1.3 if query=='second' else None,longitude=103.8 if query=='second' else None)
    points=tuple(ReferencePoint(k,k,'advertised_address','title') for k in ('first','second','third'))
    point,_,attempts=resolve_origin_reference(points,SimpleNamespace(resolve=resolve))
    assert point.label=='second' and called==['first','second'] and len(attempts)==2


def test_internal_settlement_reserve_does_not_change_original_deadline_or_primary_coverage():
    clock=Clock();deadline=ComparisonDeadline(15,clock=clock)
    def refine(row):clock.value=14;return observation(row,1)
    with comparison_scope(deadline):
        result=compare_candidates(candidates(),lambda row:observation(row,22),seconds=15,clock=clock,refine=refine)
        assert deadline.remaining()==1 and deadline.expires_at==15
    assert result['coverage']['measured_ids']==list('ABCD')
    assert result['coverage']['complete'] and result['blocked_reason'] is None
    assert result['refinement_stop_reason']=='ROUTE.COMPARISON_WORK_DEADLINE'
    assert [row['reference_minutes'] for row in result['route_observations']]==[22]*4


def test_primary_not_dispatched_during_settlement_reserve_remains_unstarted():
    clock=Clock();clock.value=14
    with comparison_scope(ComparisonDeadline(15,clock=clock)):
        result=compare_candidates(candidates(),lambda row:pytest.fail('primary in cleanup reserve'),
            seconds=15,clock=clock,refine=lambda row:None)
    assert result['coverage']['attempted_ids']==[] and not result['coverage']['complete']
    assert result['blocked_reason']=='ROUTE.COMPARISON_WORK_DEADLINE'


def test_optional_auth_failure_is_not_hidden_as_optional_work_cutoff():
    def refine(row):raise RouteProviderAuthenticationError
    with comparison_scope(ComparisonDeadline(monotonic()+15)):
        result=compare_candidates(candidates(),lambda row:observation(row,22),refine=refine)
    assert result['coverage']['measured_ids']==list('ABCD')
    assert result['blocked_reason']=='ROUTE.PROVIDER_AUTHENTICATION_FAILED'
    assert result['refinement_stop_reason'] is None


@pytest.mark.parametrize("bad_query,duplicate_query,third_query,raise_bad", [
    ("bad-source", None, None, False),
    ("bad-source", "  BAD-SOURCE  ", "third-source", False),
    ("postal code: 123456", " SINGAPORE 123456 ", "third-source", False),
    ("bad-source", "BAD-SOURCE", "third-source", True),
])
def test_F10_failed_primary_origin_is_not_retried_by_optional(
    monkeypatch, bad_query, duplicate_query, third_query, raise_bad
):
    """Original independent F10 witness, asserting the product contract."""
    from datetime import UTC, datetime
    from uuid import uuid4

    from api.commute.domain import Itinerary, RouteResult
    from api.domain.reference_points import ReferencePoint
    from api.enrichment.domain import AddressResolution
    from api.services import dynamic_places
    from api.services import reference_commutes as m
    from api.services.commute_comparison import MemoProvider
    task, listing, obs = uuid4(), uuid4(), uuid4()
    doc=SimpleNamespace(listing_id=listing,observation_id=obs)
    session=SimpleNamespace(get=lambda *a,**kw:doc,rollback=lambda:None)
    from api.enrichment.providers import AddressProviderError
    points=(ReferencePoint(bad_query,'bad label','advertised_address','address'),
            ReferencePoint('good-source','good-source','advertised_station','description'))
    if duplicate_query:
        points += (ReferencePoint(duplicate_query, 'different bad label', 'advertised_address', 'title'),
                   ReferencePoint(' GOOD-SOURCE ', 'different good label', 'advertised_station', 'title'))
    if third_query:
        points += (ReferencePoint(third_query, 'third label', 'advertised_station', 'description'),)
    bad_dispatch = m._origin_query(points[0])
    monkeypatch.setattr(m,'_fence',lambda *a,**kw:doc)
    monkeypatch.setattr(m,'load_bundles',lambda *a:{listing:{'origin_points':[p.__dict__ for p in points]}})
    monkeypatch.setattr(m,'CommuteEstimateRequest',lambda **kw:SimpleNamespace(**kw))
    monkeypatch.setattr(m,'estimate_scenario',lambda *a,**kw:SimpleNamespace(mode='transit',time_semantics='depart_at',travel_at=datetime.now(UTC),max_walk_distance_m=1000,max_transfers=3))
    monkeypatch.setattr(m,'scenario_disclosure',lambda *a:[])
    monkeypatch.setattr(m,'DestinationReferenceLookup',lambda p,**kw:p)
    def resolution(q):
        if q == bad_dispatch and raise_bad:
            raise AddressProviderError('failed source')
        return AddressResolution(query_text=q,provider='onemap',provider_version='common-elastic-v2',precision='unresolved' if q==bad_dispatch else 'building',ambiguous=False,standardized_address=None if q==bad_dispatch else q,latitude=None if q==bad_dispatch else 1.3,longitude=None if q==bad_dispatch else 103.8)
    monkeypatch.setattr(dynamic_places,'OwnedPlaceLookup',lambda *a,**kw:SimpleNamespace(resolve=lambda q:resolution(q)))
    queries=[]
    provider=MemoProvider(SimpleNamespace(resolve=lambda q:queries.append(q) or resolution(q)),'resolve')
    routes=SimpleNamespace(name='onemap',version='routing-v2',calculate=lambda q:RouteResult(status='available',itineraries=(Itinerary(total_seconds=600,total_distance_meters=1000,walking_seconds=60,transfers=0),),provider='onemap',provider_version='routing-v2',queried_at=datetime.now(UTC),evidence={'private':'no-network'}))
    state=SimpleNamespace(consultation=SimpleNamespace(listing_feedback=SimpleNamespace(revision=0)))
    steps={}
    with comparison_scope(ComparisonDeadline(monotonic()+15)):
        primary=m.reference_candidate_commute(session,user_id='private',task_id=task,preference_revision=1,listing_id=listing,anchor='destination',state=state,address_provider=provider,route_provider=routes,qualified_pool={str(listing):{'observation_id':str(obs)}},catalog_fence='private',deferred_steps=steps)
        assert primary['measured_reference_route']
        before=list(queries)
        try:
            next(steps[listing])
        except StopIteration:
            pass
        steps[listing].close()
    assert before == [bad_dispatch, 'good-source']
    assert queries == before + ([third_query] if third_query else [])


@pytest.mark.parametrize("duplicate", ["  BAD-SOURCE  ", "bad-source"])
def test_F10_initial_fallback_deduplicates_within_original_two_attempts(duplicate):
    from api.domain.reference_points import ReferencePoint
    from api.enrichment.domain import AddressResolution
    from api.services.reference_commutes import resolve_origin_reference
    queries = []
    def resolve(q):
        queries.append(q)
        good = q == "good-source"
        return AddressResolution(query_text=q, provider="onemap", provider_version="common-elastic-v2",
            precision="building" if good else "unresolved", ambiguous=False,
            latitude=1.3 if good else None, longitude=103.8 if good else None)
    points = tuple(ReferencePoint(q, str(i), "advertised_address", "source")
                   for i, q in enumerate(("bad-source", duplicate, "good-source")))
    # Every invocation has a fresh ledger: never a cross-turn negative cache.
    for _ in range(2):
        selected, _, attempts = resolve_origin_reference(points, SimpleNamespace(resolve=resolve),
            attempted_queries=set())
        assert selected == points[2]
        assert len(attempts) == 2
    assert queries == ["bad-source", "good-source"] * 2


def test_F10_station_alias_dispatch_and_identity_are_consistent():
    from api.domain.reference_points import ReferencePoint
    from api.services.reference_commutes import _origin_query, _origin_query_key
    first = ReferencePoint("native span one", "Bishan MRT", "advertised_station", "title")
    alias = ReferencePoint("native span two", "碧山", "advertised_station", "description")
    assert _origin_query(first) == _origin_query(alias)
    assert _origin_query_key(first) == _origin_query_key(alias)

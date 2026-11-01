"""Disposable PG, real reference/cache/fence paths; fixture providers only."""
from datetime import UTC, datetime, timedelta
from time import monotonic
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_advisor_routes_postgres import FixtureProvider, case, engine
from test_bounded_workflows import postgres_engine
from test_conversation_commutes import set_anchor
from test_reference_commutes import address_provider, snapshot, source_reference

from api.domain.preferences import PreferenceState
from api.domain.reference_points import ReferencePoint
from api.persistence.models import CommuteDestination, ListingSearchDocument, UserTask
from api.services import reference_commutes
from api.services.commute_comparison import compare_candidates
from api.services.commutes import PreferenceRevisionStaleError
from api.services.comparison_deadline import (
    ComparisonDeadline,
    ComparisonStopped,
    bound_session,
    comparison_scope,
)

__all__=['case','engine','postgres_engine']


def prepared(case,monkeypatch):
    set_anchor(case);source_reference(case)
    points=(ReferencePoint('Jurong East MRT','Jurong East MRT','advertised_station','title'),
        ReferencePoint('Chinatown MRT','Chinatown MRT','advertised_station','description'))
    monkeypatch.setattr(reference_commutes,'load_bundles',lambda *a:{})
    monkeypatch.setattr(reference_commutes,'origin_reference_points',lambda *a,**kw:points)
    return points


def test_real_reference_callbacks_primary_four_before_any_second_origin(case,monkeypatch):
    prepared(case,monkeypatch);before=snapshot(case);order=[];steps={};providers={}
    with Session(case.engine) as session:
        state=PreferenceState.model_validate(session.get(UserTask,case.task_id).preference_state)
        docs=[session.get(ListingSearchDocument,k) for k in case.ids[:4]]
        pool={str(d.listing_id):{'observation_id':str(d.observation_id)} for d in docs}
        def check(row):
            order.append((row.listing_id,'primary'));provider=FixtureProvider();providers[row.listing_id]=provider
            value=reference_commutes.reference_candidate_commute(session,user_id=case.owner,task_id=case.task_id,
                preference_revision=1,listing_id=row.listing_id,anchor='Public UAT destination',state=state,
                address_provider=address_provider(),route_provider=provider,qualified_pool=pool,deferred_steps=steps)
            return value|{'listing':{'listing_id':str(row.listing_id)}}
        def refine(row):
            order.append((row.listing_id,'optional'))
            try:value=next(steps[row.listing_id])
            except StopIteration:return None
            return value|{'listing':{'listing_id':str(row.listing_id)}}
        with comparison_scope(ComparisonDeadline(monotonic()+15)):
            result=compare_candidates(docs,check,seconds=15,refine=refine)
        for iterator in steps.values():iterator.close()
    assert [k for k,phase in order[:4]]==case.ids[:4]
    assert [phase for k,phase in order]==['primary']*4+['optional']*4
    assert all(p.calls==2 for p in providers.values())
    assert result['coverage']['complete'] and len(result['route_observations'])==4
    assert all(len(c['origin_measurements'])==2 for c in result['route_observations'])
    assert before==snapshot(case)


def test_refinement_rechecks_source_revision_before_any_extra_network(case,monkeypatch):
    prepared(case,monkeypatch);steps={};provider=FixtureProvider()
    with Session(case.engine) as session:
        state=PreferenceState.model_validate(session.get(UserTask,case.task_id).preference_state)
        primary=reference_commutes.reference_candidate_commute(session,user_id=case.owner,task_id=case.task_id,
            preference_revision=1,listing_id=case.ids[0],anchor='Public UAT destination',state=state,
            address_provider=address_provider(),route_provider=provider,deferred_steps=steps)
        assert primary['provider_calls']==1 and provider.calls==1
        with Session(case.engine) as writer,writer.begin():writer.get(UserTask,case.task_id).preference_revision=2
        with pytest.raises(PreferenceRevisionStaleError):next(steps[case.ids[0]])
        assert provider.calls==1


def test_expired_destination_not_reused_by_deferred_refinement(case,monkeypatch):
    prepared(case,monkeypatch);steps={};lookups=[];provider=FixtureProvider();base=address_provider()
    def resolve(q):lookups.append(q);return base.resolve(q)
    with Session(case.engine) as session:
        state=PreferenceState.model_validate(session.get(UserTask,case.task_id).preference_state)
        reference_commutes.reference_candidate_commute(session,user_id=case.owner,task_id=case.task_id,
            preference_revision=1,listing_id=case.ids[0],anchor='Public UAT destination',state=state,
            address_provider=SimpleNamespace(resolve=resolve),route_provider=provider,deferred_steps=steps)
        with Session(case.engine) as writer,writer.begin():
            d=writer.get(CommuteDestination,case.destination_id);d.expires_at=datetime.now(UTC)-timedelta(seconds=1)
        with pytest.raises(PreferenceRevisionStaleError):next(steps[case.ids[0]])
        assert provider.calls==1
        assert any('Public UAT destination' in q for q in lookups)
        steps[case.ids[0]].close()


def test_transaction_local_statement_timeout_is_remaining_not_global(case):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    with Session(case.engine) as session:
        prior=session.scalar(text("SHOW statement_timeout"));session.rollback()
        with comparison_scope(ComparisonDeadline(monotonic()+0.08)),pytest.raises(DBAPIError):
            bound_session(session);session.execute(text('SELECT pg_sleep(1)'))
        session.rollback()
        assert session.scalar(text('SHOW statement_timeout'))==prior


def test_late_actual_reference_result_rejected_without_geo_write(case,monkeypatch):
    prepared(case,monkeypatch);before=snapshot(case);clock=SimpleNamespace(value=0.)
    provider=FixtureProvider(lambda:setattr(clock,'value',16))
    with Session(case.engine) as session:
        state=PreferenceState.model_validate(session.get(UserTask,case.task_id).preference_state)
        with comparison_scope(ComparisonDeadline(15,clock=lambda:clock.value)),pytest.raises(ComparisonStopped):
            reference_commutes.reference_candidate_commute(session,user_id=case.owner,task_id=case.task_id,
                preference_revision=1,listing_id=case.ids[0],anchor='Public UAT destination',state=state,
                address_provider=address_provider(),route_provider=provider)
    assert provider.calls==1 and before==snapshot(case)


def test_late_cache_computation_does_not_publish_and_releases_only_owned_claim(postgres_engine):
    from pydantic import BaseModel

    from api.persistence.models import OwnedProviderResult
    from api.services.provider_cache import OwnedResultCache
    class Evidence(BaseModel):value:int
    clock=SimpleNamespace(value=0.)
    def compute():clock.value=14.2;return Evidence(value=7)
    with comparison_scope(ComparisonDeadline(15,clock=lambda:clock.value)),pytest.raises(ComparisonStopped):
        OwnedResultCache(postgres_engine,'v9-owner','v9-late').get({},compute,model=Evidence,
            ttl_seconds=20,usable=lambda r,n:True)
    with Session(postgres_engine) as session:
        assert not list(session.scalars(select(OwnedProviderResult).where(OwnedProviderResult.kind=='v9-late')))


def test_cachebusy_wait_stops_at_compare_deadline_without_provider_or_foreign_claim_write(postgres_engine):
    import hashlib
    import json
    from uuid import uuid4

    from pydantic import BaseModel

    from api.persistence.models import OwnedProviderResult
    from api.services.provider_cache import OwnedResultCache
    class Evidence(BaseModel):value:int
    key=hashlib.sha256(json.dumps(['v9-owner','v9-busy',{}],sort_keys=True,default=str).encode()).hexdigest()
    owner=uuid4()
    with Session(postgres_engine) as session,session.begin():
        session.add(OwnedProviderResult(cache_key=key,owner_user_id='v9-owner',kind='v9-busy',
            payload=None,lease_owner=owner,lease_expires_at=datetime.now(UTC)+timedelta(seconds=30)))
    cache=OwnedResultCache(postgres_engine,'v9-owner','v9-busy',wait_seconds=3)
    with comparison_scope(ComparisonDeadline(monotonic()+1.05)),pytest.raises(ComparisonStopped):
        cache.get({},lambda:pytest.fail('provider during foreign in-flight claim'),model=Evidence,
            ttl_seconds=20,usable=lambda r,n:True)
    assert cache.provider_calls==0
    with Session(postgres_engine) as session:
        assert session.get(OwnedProviderResult,key).lease_owner==owner


@pytest.mark.parametrize('stop_reason', ['comparison_work_deadline', 'cache_wait'])
def test_cache_wait_classifies_deadline_consumed_during_claim_io(postgres_engine, monkeypatch, stop_reason):
    """Both absolute deadlines stay fixed; only the elapsed-clock observation changes."""
    import hashlib
    import json
    from uuid import uuid4

    from pydantic import BaseModel

    from api.persistence.models import OwnedProviderResult
    from api.services.comparison_deadline import ComparisonWorkStopped
    from api.services.provider_cache import OwnedResultCache, ProviderCacheBusy

    class Evidence(BaseModel):
        value: int

    kind = 'deterministic-wait-' + stop_reason
    key = hashlib.sha256(json.dumps(['v9-owner', kind, {}], sort_keys=True, default=str).encode()).hexdigest()
    owner = uuid4()
    with Session(postgres_engine) as session, session.begin():
        session.add(OwnedProviderResult(cache_key=key, owner_user_id='v9-owner', kind=kind,
            payload=None, lease_owner=owner, lease_expires_at=datetime.now(UTC) + timedelta(seconds=30)))
    clock = SimpleNamespace(value=100., observations=0)

    def observed_clock():
        clock.observations += 1
        if clock.observations > 1:
            clock.value = 114. if stop_reason == 'comparison_work_deadline' else 103.
        return clock.value

    monkeypatch.setattr('api.services.provider_cache.monotonic', observed_clock)
    cache = OwnedResultCache(postgres_engine, 'v9-owner', kind,
        wait_seconds=30 if stop_reason == 'comparison_work_deadline' else 3)
    expected = ComparisonWorkStopped if stop_reason == 'comparison_work_deadline' else ProviderCacheBusy
    with comparison_scope(ComparisonDeadline(115., clock=lambda: clock.value)), pytest.raises(expected):
        cache.get({}, lambda: pytest.fail('provider during foreign in-flight claim'), model=Evidence,
            ttl_seconds=20, usable=lambda result, now: True)
    assert cache.provider_calls == 0
    with Session(postgres_engine) as session:
        claim = session.get(OwnedProviderResult, key)
        assert claim.lease_owner == owner and claim.payload is None


@pytest.mark.parametrize('mode',['slow_http','control_cancel','settlement_pool_unavailable'])
def test_actual_bounded_pool_http_stop_retains_accounting_and_owned_cleanup(postgres_engine,monkeypatch,mode):
    """F04 actual supported pool, not a QueuePool fixture or mocked DB checkout.

    Negative resource-loss case explicitly proves durable pending, NOT guaranteed
    terminalization when the database cannot be checked out before original D.
    """
    import asyncio
    from uuid import uuid4

    import httpx
    from sqlalchemy import text
    from test_bounded_workflows import _task

    from api.commute.domain import Coordinate, RouteQuery
    from api.commute.providers import OneMapRouteProvider
    from api.config import settings
    from api.persistence.connection_pool import create_bounded_engine
    from api.persistence.models import (
        OwnedProviderResult,
        RouteProviderCall,
        RouteProviderHealth,
    )
    from api.services.comparison_deadline import current_deadline
    from api.services.route_budget import BudgetedRouteProvider

    with postgres_engine.connect() as connection:
        schema=connection.scalar(text('SELECT current_schema()'))
    url=postgres_engine.url.update_query_dict({'options':'-csearch_path='+schema})
    def remaining():
        deadline=current_deadline()
        return deadline.remaining() if deadline else None
    def stopped():raise ComparisonStopped('database_checkout_deadline')
    bounded=create_bounded_engine(url,remaining=remaining,stopped=stopped,max_size=1)
    monkeypatch.setattr(settings,'ROUTE_PROVIDER_ENABLED',True)
    owner='v9-settlement-'+uuid4().hex
    with Session(bounded) as session,session.begin():
        task=_task(session,user_id=owner);task_id=task.id
        health=session.get(RouteProviderHealth,'onemap')
        before=int((health.call_budget_state or {}).get('month_count',0)) if health else 0
    started=[];closed=[];held=[]
    async def handler(request):
        started.append(monotonic())
        if mode=='settlement_pool_unavailable':held.append(bounded.connect())
        try:await asyncio.sleep(10)
        finally:closed.append(monotonic())
        return httpx.Response(200,json={})
    client=httpx.AsyncClient
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kw:client(transport=httpx.MockTransport(handler),**kw))
    provider=BudgetedRouteProvider(OneMapRouteProvider('synthetic-private-token-no-network',timeout_seconds=3),
        bind=bounded,user_id=owner,task_id=task_id,cache_enabled=True)
    query=RouteQuery(origin=Coordinate(latitude=1.3,longitude=103.8),
        destination=Coordinate(latitude=1.31,longitude=103.81),mode='transit',
        time_semantics='depart_at',travel_at=datetime.now(UTC)+timedelta(days=1))
    begin=monotonic();deadline=ComparisonDeadline(begin+1.5,
        control=(lambda:not started) if mode=='control_cancel' else None)
    try:
        with comparison_scope(deadline),pytest.raises(ComparisonStopped):provider.calculate(query)
        assert len(started)==len(closed)==1 and closed[0]-begin<0.8
        assert provider.provider_calls==1
        # Audit queries below are post-execution test observation, not a retry or
        # out-of-deadline cleanup of the original provider call/cache claim.
        for connection in held:connection.close()
        held.clear()
        with Session(bounded) as session:
            call=session.scalars(select(RouteProviderCall).where(RouteProviderCall.task_id==task_id)).one()
            caches=list(session.scalars(select(OwnedProviderResult).where(OwnedProviderResult.owner_user_id==owner)))
            health=session.get(RouteProviderHealth,'onemap')
            assert health.call_budget_state['month_count']==before+1 # no refund/reset
            if mode=='settlement_pool_unavailable':
                assert call.status=='reserved' and call.finished_at is None
                assert any(c.lease_owner is not None and c.payload is None for c in caches)
            else:
                assert call.status=='failed' and call.finished_at is not None
                assert call.reason_code in {'ROUTE.COMPARISON_WORK_DEADLINE','ROUTE.COMPARISON_CANCELLED'}
                assert not caches # no late success payload and no orphaned claim
                assert monotonic()<deadline.expires_at
    finally:
        for connection in held:connection.close()
        bounded.dispose()

"""Cache identity, failures and concurrent reads never weaken tenant fences."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Lock
from time import sleep

import pytest
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_bounded_workflows import postgres_engine

from api.persistence.models import OwnedProviderResult
from api.services.provider_cache import OwnedResultCache

__all__ = ["postgres_engine"]


class Evidence(BaseModel):
    value: int


def test_identical_concurrent_owner_reads_coalesce_but_other_owner_and_time_do_not(postgres_engine):
    calls, lock = [], Lock()
    def compute():
        with lock:
            calls.append(1)
        sleep(0.1)
        return Evidence(value=7)
    def read(owner="a", time=1):
        cache = OwnedResultCache(postgres_engine,owner,"test")
        value = cache.get({"time":time},compute,model=Evidence,ttl_seconds=20,usable=lambda r,n:True)
        return value,cache.last_hit,cache.provider_calls
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows=list(pool.map(lambda _:read(),range(2)))
    assert len(calls)==1 and sum(x[2] for x in rows)==1 and sum(x[1] for x in rows)==1
    assert read()[1]
    read("other")
    read(time=2)
    assert len(calls)==3


def test_failed_or_unusable_results_are_not_cached_and_expiry_recomputes(postgres_engine):
    cache=OwnedResultCache(postgres_engine,"a","test-failure")
    def fail():
        raise ValueError("provider failed")
    with pytest.raises(ValueError,match="provider failed"):
        cache.get({},fail,model=Evidence,ttl_seconds=1,usable=lambda r,n:True)
    assert cache.get({},lambda:Evidence(value=1),model=Evidence,ttl_seconds=1,usable=lambda r,n:False).value==1
    with Session(postgres_engine) as s:
        assert not list(s.scalars(select(OwnedProviderResult).where(OwnedProviderResult.kind=="test-failure")))
    kwargs={"model":Evidence,"ttl_seconds":20,"usable":lambda r,n:True}
    cache.get({},lambda:Evidence(value=2),**kwargs)
    with Session(postgres_engine) as s,s.begin():
        row=s.scalars(select(OwnedProviderResult).where(OwnedProviderResult.kind=="test-failure")).one()
        row.expires_at=datetime.now(UTC)-timedelta(seconds=1)
    assert cache.get({},lambda:Evidence(value=3),**kwargs).value==3 and not cache.last_hit


def test_corrupt_fresh_payload_is_not_served(postgres_engine):
    cache=OwnedResultCache(postgres_engine,"a","test-corrupt")
    kwargs={"model":Evidence,"ttl_seconds":20,"usable":lambda r,n:True}
    cache.get({},lambda:Evidence(value=2),**kwargs)
    with Session(postgres_engine) as s,s.begin():
        s.scalars(select(OwnedProviderResult).where(OwnedProviderResult.kind=="test-corrupt")).one().payload={"invalid":True}
    assert cache.get({},lambda:Evidence(value=4),**kwargs).value==4

"""Owned read-through measurements; never a task/source/permission authority.

Claim in a short transaction, release it BEFORE external I/O, and publish only if
the lease is still owned. Concurrent identical reads wait within a bounded budget;
failed/unresolved results are not negative-cached. All callers retain their normal
source/revision fence before and after using either a cached or a measured result.
"""
import hashlib
import json
from datetime import UTC, datetime, timedelta
from time import monotonic, sleep
from uuid import uuid4

from sqlalchemy import delete, inspect, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from api.persistence.models import OwnedProviderResult


class ProviderCacheBusy(RuntimeError):
    pass


class OwnedResultCache:
    def __init__(self, bind, owner, kind, *, wait_seconds=3):
        self.bind, self.owner, self.kind = bind, owner, kind
        self.wait_seconds = wait_seconds
        self.last_hit = False
        self.provider_calls = 0

    def get(self, request, compute, *, model, ttl_seconds, usable):
        self.last_hit = False
        if not inspect(self.bind).has_table("owned_provider_results"):
            self.provider_calls += 1
            return compute()
        key = hashlib.sha256(json.dumps([self.owner,self.kind,request],sort_keys=True,default=str).encode()).hexdigest()
        claim = uuid4()
        stop = monotonic() + self.wait_seconds
        while True:
            now = datetime.now(UTC)
            with Session(self.bind) as session, session.begin():
                expired = select(OwnedProviderResult.cache_key).where(
                    OwnedProviderResult.owner_user_id==self.owner,
                    or_((OwnedProviderResult.expires_at<=now) & OwnedProviderResult.lease_owner.is_(None),
                        OwnedProviderResult.lease_expires_at<=now)).limit(32)
                session.execute(delete(OwnedProviderResult).where(OwnedProviderResult.cache_key.in_(expired)))
                row = session.scalar(select(OwnedProviderResult).where(
                    OwnedProviderResult.cache_key==key, OwnedProviderResult.owner_user_id==self.owner))
                if row and row.payload is not None and row.expires_at and row.expires_at > now:
                    try:
                        result = model.model_validate(row.payload)
                        valid = usable(result, now)
                    except (ValueError, TypeError):
                        valid = False
                    if valid:
                        self.last_hit = True
                        return result
                    session.execute(delete(OwnedProviderResult).where(OwnedProviderResult.cache_key==key,
                        OwnedProviderResult.owner_user_id==self.owner, OwnedProviderResult.lease_owner.is_(None),
                        OwnedProviderResult.expires_at==row.expires_at))
                statement = insert(OwnedProviderResult).values(cache_key=key, owner_user_id=self.owner,
                    kind=self.kind, payload=None, lease_owner=claim, lease_expires_at=now+timedelta(seconds=30))
                claimed = session.execute(statement.on_conflict_do_update(index_elements=[OwnedProviderResult.cache_key],
                    set_={"payload":None,"expires_at":None,"lease_owner":claim,"lease_expires_at":now+timedelta(seconds=30)},
                    where=(OwnedProviderResult.owner_user_id==self.owner)
                        & or_(OwnedProviderResult.payload.is_(None),OwnedProviderResult.expires_at.is_(None),OwnedProviderResult.expires_at<=now)
                        & or_(OwnedProviderResult.lease_owner.is_(None),OwnedProviderResult.lease_expires_at<=now)).returning(OwnedProviderResult.lease_owner)).scalar_one_or_none()
            if claimed == claim:
                break
            if monotonic() >= stop:
                raise ProviderCacheBusy("PROVIDER.CACHE_IN_FLIGHT")
            sleep(0.04)
        try:
            self.provider_calls += 1
            result = compute()
            now = datetime.now(UTC)
            if usable(result,now):
                expires = now+timedelta(seconds=ttl_seconds)
                if getattr(result,"queried_at",None):
                    expires = min(expires,result.queried_at+timedelta(seconds=ttl_seconds))
                with Session(self.bind) as session, session.begin():
                    session.execute(update(OwnedProviderResult).where(OwnedProviderResult.cache_key==key,
                        OwnedProviderResult.owner_user_id==self.owner,OwnedProviderResult.lease_owner==claim).values(
                        payload=result.model_dump(mode="json"),expires_at=expires,lease_owner=None,lease_expires_at=None))
            return result
        finally:
            # Also releases failures/unresolved results; no other claimant is touched.
            with Session(self.bind) as session, session.begin():
                session.execute(delete(OwnedProviderResult).where(OwnedProviderResult.cache_key==key,
                    OwnedProviderResult.owner_user_id==self.owner,OwnedProviderResult.lease_owner==claim))


class CachedAddressProvider:
    def __init__(self, provider, *, bind, user_id):
        self.provider = provider
        self.timeout_seconds = getattr(provider,"timeout_seconds",0.8)
        auth = hashlib.sha256(getattr(provider,"token","").encode()).hexdigest()
        self.cache = OwnedResultCache(bind,user_id,"address:onemap-common-elastic-v2:"+auth,
            wait_seconds=min(3,self.timeout_seconds+0.5))

    def resolve(self, query):
        from api.enrichment.domain import AddressResolution
        from api.enrichment.providers import AddressProviderError
        try:
            return self.cache.get({"query":query},lambda:self.provider.resolve(query),model=AddressResolution,
                ttl_seconds=86400,usable=lambda r,now:not r.ambiguous and r.latitude is not None
                and r.precision in {"building","postal"})
        except ProviderCacheBusy:
            raise AddressProviderError("ADDRESS.CACHE_IN_FLIGHT") from None

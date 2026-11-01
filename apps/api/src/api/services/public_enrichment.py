"""Approved public evidence events. No user destinations or route queue access."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from api.config import settings
from api.enrichment.geo_evidence import usable_geo_fact
from api.enrichment.providers import (
    AddressProviderAuthenticationError,
    OneMapAddressProvider,
)
from api.persistence.models import AdvisorEnrichmentOutbox as Job
from api.persistence.models import (
    GeoProviderSnapshot,
    Listing,
    ListingAmenitySummary,
    ListingObservation,
    Property,
    PropertyGeoFact,
    RouteProviderHealth,
    Unit,
)

POLICY_VERSION = "public-enrichment-v1"


def now():
    return datetime.now(UTC)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str).encode()
    ).hexdigest()


class PublicContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy_version: str = POLICY_VERSION
    source_event: str
    observation_id: UUID
    query_signature: str
    geo_id: UUID | None = None
    snapshot_signature: str = ""
    manual_request_id: UUID | None = None


class PublicEnrichmentUnavailable(RuntimeError):
    code = "ENRICHMENT.AUTOMATION_DISABLED"
    retryable = False


class PublicBudgetUnavailable(PublicEnrichmentUnavailable):
    code = "ENRICHMENT.SEARCH_BUDGET_EXHAUSTED"


def current_observation(session, listing_id):
    return session.scalar(
        select(ListingObservation)
        .where(ListingObservation.listing_id == listing_id)
        .order_by(
            ListingObservation.observed_at.desc(),
            ListingObservation.created_at.desc(),
            ListingObservation.id.desc(),
        )
        .limit(1)
    )


def current_geo(session, property_id):
    return session.scalar(
        select(PropertyGeoFact)
        .where(
            PropertyGeoFact.property_id == property_id,
            PropertyGeoFact.is_current.is_(True),
        )
        .execution_options(populate_existing=True)
    )


def property_query(prop):
    return prop.postal_code or prop.address or prop.name or ""


def query_signature(prop):
    # Include source address even when a postal query exists, so a changed source
    # cannot silently authorize an old building coordinate.
    return digest([prop.address, prop.postal_code, prop.name])


def snapshot_signature(session):
    return digest(
        [
            (str(row.id), row.status, row.checksum, row.expires_at)
            for row in session.scalars(
                select(GeoProviderSnapshot).order_by(GeoProviderSnapshot.id)
            )
        ]
    )


def approved_listing(session, listing_id):
    listing = session.scalar(
        select(Listing)
        .where(Listing.id == listing_id)
        .execution_options(populate_existing=True)
    )
    if listing is not None:
        session.expire(listing, ["unit"])
    if (
        listing is None
        or listing.unit is None
        or listing.status == "unavailable"
        or listing.publication_status == "archived"
    ):
        return None
    observation = current_observation(session, listing_id)
    if observation is None or not (
        listing.publication_status == "published"
        or observation.source_provenance in {"approved", "user_provided"}
    ):
        return None
    return listing, observation, listing.unit.property


def enqueue_listing(
    session, listing_id, *, manual_request_id=None, source_event="listing.approved"
):
    if not settings.PUBLIC_ENRICHMENT_ENABLED:
        return None
    approved = approved_listing(session, listing_id)
    if approved is None:
        return None
    listing, observation, prop = approved
    geo = current_geo(session, prop.id)
    precise = usable_geo_fact(geo, property_record=prop)
    context = PublicContext(
        source_event=source_event,
        observation_id=observation.id,
        query_signature=query_signature(prop),
        geo_id=geo.id if geo else None,
        snapshot_signature=snapshot_signature(session) if precise else "",
        manual_request_id=manual_request_id,
    )
    return enqueue(session, listing, prop, "poi" if precise else "geo", context)


def enqueue(session, listing, prop, kind, context):
    payload = context.model_dump(mode="json")
    identity = digest([POLICY_VERSION, kind, str(listing.id), str(prop.id), payload])
    values = {
        "kind": kind,
        "listing_id": listing.id,
        "property_id": prop.id,
        "identity_key": identity,
        "payload": {
            "context": payload,
            "attempt_history": [],
            "cache_hit": kind == "poi" and context.source_event == "listing.approved",
        },
        "status": "queued",
        "attempts": 0,
        "available_at": now(),
        "created_at": now(),
        "updated_at": now(),
    }
    session.execute(
        insert(Job)
        .values(**values)
        .on_conflict_do_nothing(index_elements=[Job.identity_key])
    )
    return session.scalar(select(Job).where(Job.identity_key == identity))


def geo_confirmed(session, property_id):
    if not settings.PUBLIC_ENRICHMENT_ENABLED:
        return
    prop = session.get(Property, property_id)
    if prop is None or not usable_geo_fact(
        current_geo(session, property_id), property_record=prop
    ):
        session.execute(
            update(ListingAmenitySummary)
            .where(ListingAmenitySummary.property_id == property_id)
            .values(
                stale=True,
                coverage_status="stale",
                failure_code="ENRICHMENT.GEO_UNRESOLVED",
            )
        )
        return
    for listing_id in session.scalars(
        select(Listing.id)
        .join(Unit, Listing.unit_id == Unit.id)
        .where(Unit.property_id == property_id)
    ):
        enqueue_listing(session, listing_id, source_event="listing.geo_confirmed")


def snapshot_changed(session):
    if not settings.PUBLIC_ENRICHMENT_ENABLED:
        return
    # No remote request here; only recomputation from the registered snapshot.
    for property_id in session.scalars(
        select(PropertyGeoFact.property_id)
        .where(PropertyGeoFact.is_current.is_(True))
        .distinct()
    ):
        geo_confirmed(session, property_id)


def require_fence(session, job):
    try:
        context = PublicContext.model_validate(job.payload.get("context", {}))
    except ValidationError:
        return None
    if context.policy_version != POLICY_VERSION:
        return None
    approved = approved_listing(session, job.listing_id)
    if approved is None:
        return None
    listing, observation, prop = approved
    # Lock the source parent before publishing any derived evidence.
    session.refresh(prop, with_for_update=True)
    session.refresh(listing, with_for_update=True)
    observation = current_observation(session, listing.id)
    geo = current_geo(session, prop.id)
    if (
        observation is None
        or observation.id != context.observation_id
        or prop.id != job.property_id
        or query_signature(prop) != context.query_signature
        or (geo.id if geo else None) != context.geo_id
    ):
        return None
    if job.kind == "poi" and (
        not usable_geo_fact(geo, property_record=prop)
        or snapshot_signature(session) != context.snapshot_signature
    ):
        return None
    return listing, prop, geo


def claim(session, worker_id):
    if not settings.PUBLIC_ENRICHMENT_ENABLED:
        return None
    if worker_id != settings.ENRICHMENT_WORKER_ID and not worker_id.startswith(
        settings.ENRICHMENT_WORKER_ID + ":"
    ):
        raise PermissionError("dedicated public-enrichment identity required")
    row = session.scalar(
        select(Job)
        .where(
            Job.kind.in_(("geo", "poi")),
            Job.batch_id.is_(None),
            Job.status.in_(("queued", "running")),
            Job.available_at <= now(),
            or_(Job.lease_expires_at.is_(None), Job.lease_expires_at <= now()),
        )
        .order_by(Job.available_at, Job.created_at)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if row is None:
        return None
    if row.attempts >= 3:
        row.status, row.last_error_code = (
            "failed",
            "ENRICHMENT.LEASE_ATTEMPTS_EXHAUSTED",
        )
        return None
    # Per-property serialize geo work without holding a transaction across HTTP.
    if row.kind == "geo":
        locked = session.scalar(
            text("select pg_try_advisory_xact_lock(hashtext(:identity))"),
            {"identity": "public-geo:" + str(row.property_id)},
        )
        if not locked or session.scalar(
            select(Job.id)
            .where(
                Job.kind == "geo",
                Job.property_id == row.property_id,
                Job.id != row.id,
                Job.status == "running",
                Job.lease_expires_at > now(),
            )
            .limit(1)
        ):
            row.available_at = now() + timedelta(seconds=2)
            return None
    row.status, row.lease_owner = "running", worker_id
    row.attempts += 1
    row.lease_expires_at, row.updated_at = now() + timedelta(seconds=30), now()
    return row.id


def reserve_search(session, job):
    if not (settings.ONEMAP_SEARCH_TOKEN or settings.ONEMAP_ROUTE_TOKEN).strip():
        error = PublicEnrichmentUnavailable()
        error.code = "ENRICHMENT.SEARCH_NOT_CONFIGURED"
        raise error
    session.execute(
        text("select pg_advisory_xact_lock(hashtext('public-search-budget'))")
    )
    health = session.scalar(
        select(RouteProviderHealth)
        .where(RouteProviderHealth.provider == "onemap-search")
        .with_for_update()
    )
    if health is None:
        health = RouteProviderHealth(
            provider="onemap-search", consecutive_failures=0, call_budget_state={}
        )
        session.add(health)
    if health.circuit_open_until and health.circuit_open_until > now():
        error = PublicEnrichmentUnavailable()
        error.code = "ENRICHMENT.SEARCH_CIRCUIT_OPEN"
        raise error
    local = now().astimezone(ZoneInfo("Asia/Singapore"))
    day, month = local.date().isoformat(), local.strftime("%Y-%m")
    state = dict(health.call_budget_state or {})
    daily = state.get("day_count", 0) if state.get("day") == day else 0
    monthly = state.get("month_count", 0) if state.get("month") == month else 0
    if (
        (settings.ENRICHMENT_DAY_CALL_BUDGET is not None
         and daily >= settings.ENRICHMENT_DAY_CALL_BUDGET)
        or (settings.ENRICHMENT_MONTH_CALL_BUDGET is not None
            and monthly >= settings.ENRICHMENT_MONTH_CALL_BUDGET)
    ):
        raise PublicBudgetUnavailable
    # Count only currently reserved public HTTP attempts, never private routes.
    active = (
        session.scalar(
            select(func.count())
            .select_from(Job)
            .where(
                Job.kind == "geo",
                Job.status == "running",
                Job.id != job.id,
                Job.lease_expires_at > now(),
                Job.payload["http_reserved"].astext == "true",
            )
        )
        or 0
    )
    if active >= 2:
        error = PublicEnrichmentUnavailable()
        error.code = "ENRICHMENT.SEARCH_CONCURRENCY"
        error.retryable = True
        raise error
    health.call_budget_state = {
        "day": day,
        "month": month,
        "day_count": daily + 1,
        "month_count": monthly + 1,
    }
    history = list(job.payload.get("attempt_history", []))
    history.append({"reserved_at": now().isoformat(), "status": "reserved"})
    job.payload = job.payload | {"http_reserved": True, "attempt_history": history}


def run_public_once(*, bind=None, provider=None, worker_id=None):
    from api.persistence.session import engine
    from api.services.enrichment import EnrichmentService

    active_bind = bind if bind is not None else engine
    active_worker = worker_id or settings.ENRICHMENT_WORKER_ID
    with Session(active_bind) as session, session.begin():
        job_id = claim(session, active_worker)
    if job_id is None:
        return False
    resolution, error, queried, cached = None, None, False, False
    query_ready, latency_ms = False, None
    try:
        with Session(active_bind) as session, session.begin():
            job = session.get(Job, job_id)
            current = require_fence(session, job)
            if not current:
                raise ValueError("ENRICHMENT.SOURCE_STALE")
            _, prop, geo = current
            cached = bool(job.payload.get("cache_hit", False))
            if job.kind == "geo":
                if usable_geo_fact(geo, property_record=prop):
                    cached = True
                else:
                    query = property_query(prop)
                    if not query.strip() or len(query) > 500:
                        error = PublicEnrichmentUnavailable()
                        error.code = "ENRICHMENT.GEO_QUERY_UNRESOLVED"
                        raise error
                    reserve_search(session, job)
                    query_ready = True
        if query_ready:
            queried = True
            started = time.monotonic()
            try:
                resolution = (
                    provider
                    or OneMapAddressProvider(
                        token=settings.ONEMAP_SEARCH_TOKEN
                        or settings.ONEMAP_ROUTE_TOKEN
                    )
                ).resolve(query)
            finally:
                latency_ms = round((time.monotonic() - started) * 1000)
    except Exception as exc:  # noqa: BLE001
        error = exc
    with Session(active_bind) as session, session.begin():
        job = session.scalar(select(Job).where(Job.id == job_id).with_for_update())
        if (
            job is None
            or job.status != "running"
            or job.lease_owner != active_worker
            or job.lease_expires_at <= now()
        ):
            return True
        current = require_fence(session, job)
        if current is None:
            job.status, job.last_error_code = "stale", "ENRICHMENT.SOURCE_STALE"
        elif error:
            code = getattr(error, "code", "ENRICHMENT.PUBLIC_UNAVAILABLE")
            job.last_error_code = code
            retryable = getattr(error, "retryable", False)
            if code == "ENRICHMENT.SEARCH_CONCURRENCY":
                job.attempts -= 1
            job.status = "queued" if retryable and job.attempts < 3 else "failed"
            job.available_at = now() + timedelta(seconds=2**job.attempts)
            session.execute(
                update(ListingAmenitySummary)
                .where(ListingAmenitySummary.listing_id == job.listing_id)
                .values(stale=True, coverage_status="stale", failure_code=code)
            )
        else:
            listing, prop, geo = current
            if job.kind == "geo":
                if resolution is not None:
                    geo = EnrichmentService(session)._append_geo_fact(prop, resolution)
                geo_confirmed(session, prop.id)
                job.status, job.last_error_code = (
                    ("succeeded", None)
                    if usable_geo_fact(geo, property_record=prop)
                    else ("failed", "ENRICHMENT.GEO_UNRESOLVED")
                )
            else:
                summary = EnrichmentService(session).recompute_listing(listing.id)
                job.status, job.last_error_code = (
                    ("succeeded", None)
                    if summary.covered_categories and not summary.stale
                    else (
                        "failed",
                        summary.failure_code or "ENRICHMENT.POI_COVERAGE_UNAVAILABLE",
                    )
                )
        history = list(job.payload.get("attempt_history", []))
        if queried and history:
            history[-1] = history[-1] | {
                "status": "failed" if error else "succeeded",
                "reason": getattr(error, "code", None),
                "latency_ms": latency_ms,
            }
        job.payload = job.payload | {
            "http_reserved": False,
            "cache_hit": cached,
            "attempt_history": history,
        }
        if queried:
            health = session.scalar(
                select(RouteProviderHealth)
                .where(RouteProviderHealth.provider == "onemap-search")
                .with_for_update()
            )
            health.consecutive_failures = (
                health.consecutive_failures + 1 if error else 0
            )
            health.last_error_code = getattr(error, "code", None)
            if (
                isinstance(error, AddressProviderAuthenticationError)
                or health.consecutive_failures >= 3
            ):
                health.circuit_open_until = now() + timedelta(minutes=1)
            elif not error:
                health.circuit_open_until = None
        job.lease_owner, job.lease_expires_at, job.updated_at = None, None, now()
    return True


def public_health(session):
    from api.enrichment.automation_domain import PublicEnrichmentHealth

    rows = list(
        session.scalars(
            select(Job).where(Job.kind.in_(("geo", "poi")), Job.batch_id.is_(None))
        )
    )
    attempts = [
        attempt for row in rows for attempt in row.payload.get("attempt_history", [])
    ]
    latencies = sorted(
        a["latency_ms"] for a in attempts if a.get("latency_ms") is not None
    )
    health = session.get(RouteProviderHealth, "onemap-search")
    return PublicEnrichmentHealth(
        enabled=settings.PUBLIC_ENRICHMENT_ENABLED,
        search_configured=bool(
            (settings.ONEMAP_SEARCH_TOKEN or settings.ONEMAP_ROUTE_TOKEN).strip()
        ),
        queue={
            status: sum(row.status == status for row in rows)
            for status in ("queued", "running", "succeeded", "failed", "stale")
        },
        reserved_search_attempts=len(attempts),
        actual_search_attempts=sum(
            a["status"] in {"succeeded", "failed"} for a in attempts
        ),
        search_successes=sum(a["status"] == "succeeded" for a in attempts),
        search_failures=sum(a["status"] == "failed" for a in attempts),
        cache_hits=sum(row.payload.get("cache_hit", False) for row in rows),
        dead_letters=sum(row.status == "failed" and row.attempts >= 3 for row in rows),
        mean_latency_ms=sum(latencies) / len(latencies) if latencies else None,
        p95_latency_ms=latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))]
        if latencies
        else None,
        budget_usage=health.call_budget_state if health else {},
        limits={
            "daily": settings.ENRICHMENT_DAY_CALL_BUDGET,
            "monthly": settings.ENRICHMENT_MONTH_CALL_BUDGET,
            "concurrency": 2,
        },
        circuit_open_until=health.circuit_open_until.isoformat()
        if health and health.circuit_open_until
        else None,
    )

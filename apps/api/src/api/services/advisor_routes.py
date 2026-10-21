"""Server-owned internal TopN outbox; user and model never select its candidate IDs."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from api.commute.advisor_domain import (
    ROUTE_ADVICE_VERSION,
    ROUTE_ADVISOR_VERSION,
    AdvisorRouteRequest,
)
from api.config import settings
from api.domain.advisor_ranking import rank_search_result
from api.domain.preferences import PreferenceState
from api.domain.workflows import WorkflowPhase
from api.enrichment.geo_evidence import precise_geo_predicate
from api.persistence.models import (
    AdvisorEnrichmentOutbox,
    AdvisorRouteBatch,
    CommuteDestination,
    CommuteRouteCache,
    Listing,
    ListingSearchDocument,
    PropertyGeoFact,
    Unit,
)
from api.services.commutes import (
    CommuteConflictError,
    CommuteNotFoundError,
    CommuteService,
)
from api.services.rental_preferences import RentalPreferenceService
from api.services.rental_search import search_request_for_preferences
from api.services.search import _projection_metadata, search_listings
from api.services.workflows import RentalWorkflowService


def _now():
    return datetime.now(UTC)


def _geo_identity(fact):
    if fact is None:
        return None
    return {
        "id": str(fact.id),
        "revision": fact.revision,
        "point": [f"{float(fact.latitude):.6f}", f"{float(fact.longitude):.6f}"],
        "provider": fact.provider,
        "provider_version": fact.provider_version,
        "expires_at": fact.expires_at.astimezone(UTC).isoformat(),
    }


def _hash(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class RouteOriginUnresolvedError(CommuteConflictError):
    code = "ROUTE.ORIGIN_UNRESOLVED"


class AdvisorRouteService:
    def __init__(self, session: Session):
        self.session = session

    def start(
        self, *, user_id: str, request: AdvisorRouteRequest, top_n_limit: int = 10
    ):
        commute = CommuteService(self.session)
        task = commute._owned_task(user_id, request.task_id, lock=True)
        commute._require_revision(task, request.preference_revision)
        state = PreferenceState.model_validate(task.preference_state or {})
        if request.feedback_revision != state.consultation.listing_feedback.revision:
            raise CommuteConflictError("listing feedback context changed")
        if task.status != "active" or task.task_type != "find_home":
            raise CommuteConflictError("active find-home task required")
        destination = commute.require_route_destination(
            user_id=user_id,
            task_id=request.task_id,
            destination_id=request.destination_id,
            preference_revision=request.preference_revision,
        )
        identity = _hash(request.model_dump(mode="json"))
        existing = self.session.scalar(
            select(AdvisorRouteBatch).where(
                AdvisorRouteBatch.user_id == user_id,
                AdvisorRouteBatch.task_id == task.id,
                AdvisorRouteBatch.idempotency_key == identity,
            )
        )
        if existing:
            return existing
        # Same client message ID with different semantics is not a new authorization.
        prior = self.session.scalar(
            select(AdvisorRouteBatch).where(
                AdvisorRouteBatch.task_id == task.id,
                AdvisorRouteBatch.query["client_request_id"].astext
                == str(request.client_request_id),
            )
        )
        if prior:
            raise CommuteConflictError(
                "route request identity was reused with different input"
            )
        state = PreferenceState.model_validate(task.preference_state or {})
        result = rank_search_result(
            state, search_listings(self.session, search_request_for_preferences(state), excluded_listing_ids=state.consultation.listing_feedback.rejected_listing_ids)
        )
        ids = [item.listing_id for item in result.listings[:50]]
        origins = (
            dict(
                self.session.execute(
                    select(Listing.id, PropertyGeoFact)
                    .join(Unit, Listing.unit_id == Unit.id)
                    .join(
                        PropertyGeoFact, PropertyGeoFact.property_id == Unit.property_id
                    )
                    .where(Listing.id.in_(ids), precise_geo_predicate())
                ).all()
            )
            if ids
            else {}
        )
        pool = {
            str(item.listing_id): {
                "observation_id": str(item.observation_id),
                "origin_id": str(origins[item.listing_id].id)
                if item.listing_id in origins
                else None,
                "origin_evidence": _geo_identity(origins.get(item.listing_id)),
            }
            for item in result.listings[:50]
        }
        catalog = (
            result.projection.catalog_revision
            if result.projection
            else _projection_metadata(self.session).catalog_revision
        )
        top = list(pool)[: max(1, min(10, top_n_limit))]
        workflow = RentalWorkflowService(self.session)
        run = workflow.start(
            user_id=user_id,
            task_id=task.id,
            client_message_id="advisor-route:" + str(request.client_request_id),
            request_hash=identity,
            expected_preference_revision=task.preference_revision,
            release_id=None,
            max_tool_calls=10,
            time_budget_ms=120_000,
            lease_owner="advisor-route-outbox",
            lease_seconds=120,
        ).run
        for phase, reason in [
            (WorkflowPhase.VALIDATING, "explicit_route_inputs"),
            (WorkflowPhase.QUERYING, "internal50_qualified"),
            (WorkflowPhase.ENRICHING, "internal_top10_route_outbox"),
        ]:
            workflow.transition(run, phase, reason=reason)
        configured = settings.route_provider_ready
        batch = AdvisorRouteBatch(
            user_id=user_id,
            task_id=task.id,
            workflow_run_id=run.id,
            idempotency_key=identity,
            preference_revision=task.preference_revision,
            catalog_revision=catalog,
            destination_id=destination.id,
            destination_revision=destination.revision,
            query=request.model_dump(mode="json")
            | {
                "policy_version": ROUTE_ADVISOR_VERSION,
                "advice_version": ROUTE_ADVICE_VERSION,
                "provider_call_limit": max(1, min(10, top_n_limit)),
                "provider": "onemap",
                "provider_version": "routing-v2",
                "destination_fact": {
                    "latitude": f"{float(destination.latitude):.6f}",
                    "longitude": f"{float(destination.longitude):.6f}",
                    "provider_version": destination.provider_version,
                },
            },
            pool=pool,
            status="queued" if configured and top else "failed",
            failure_code=None
            if configured and top
            else (
                "ROUTE.PROVIDER_NOT_CONFIGURED"
                if not configured
                else "ROUTE.NO_QUALIFIED_CANDIDATES"
            ),
            created_at=_now(),
            expires_at=min(_now() + timedelta(seconds=120), destination.expires_at),
            purge_after=_now() + timedelta(days=30),
        )
        self.session.add(batch)
        self.session.flush()
        if batch.status == "failed":
            workflow.fail_run(run, code=batch.failure_code, retryable=False)
        else:
            for listing_id in top:
                self.session.add(
                    AdvisorEnrichmentOutbox(
                        kind="route",
                        batch_id=batch.id,
                        listing_id=UUID(listing_id),
                        identity_key=_hash(
                            {"batch": str(batch.id), "listing": listing_id}
                        ),
                        payload={},
                        status="queued",
                        attempts=0,
                        available_at=_now(),
                        created_at=_now(),
                        updated_at=_now(),
                    )
                )
            run.tool_calls_used = len(top)
            workflow.append_event(
                run,
                "route.batch.queued",
                {
                    "policy_version": ROUTE_ADVISOR_VERSION,
                    "internal_pool_count": len(pool),
                    "route_top_n": len(top),
                    "preference_revision": task.preference_revision,
                },
            )
        self.session.flush()
        return batch

    def owned(self, *, user_id: str, batch_id: UUID):
        batch = self.session.scalar(
            select(AdvisorRouteBatch).where(
                AdvisorRouteBatch.id == batch_id, AdvisorRouteBatch.user_id == user_id
            )
        )
        if batch is None:
            raise CommuteNotFoundError
        CommuteService(self.session)._owned_task(user_id, batch.task_id)
        return batch

    def fence(self, batch, *, lock=False):
        if batch.query.get("advice_version") != ROUTE_ADVICE_VERSION:
            return False
        task = CommuteService(self.session)._owned_task(
            batch.user_id, batch.task_id, lock=lock
        )
        if (
            task.status != "active"
            or task.task_type != "find_home"
            or task.preference_revision != batch.preference_revision
            or PreferenceState.model_validate(task.preference_state or {}).consultation.listing_feedback.revision != batch.query.get("feedback_revision", 0)
            or (batch.status != "completed" and batch.expires_at <= _now())
        ):
            return False
        if batch.status == "completed" and batch.snapshot_id:
            from api.persistence.models import RentalRecommendationSnapshot

            snapshot = self.session.get(RentalRecommendationSnapshot, batch.snapshot_id)
            if snapshot is None:
                return False
            ids = [
                UUID(value)
                for value in snapshot.response_payload.get("binding", {})
                .get("route_evidence_revisions", {})
                .values()
            ]
            if ids:
                fresh = self.session.scalars(
                    select(CommuteRouteCache.id).where(
                        CommuteRouteCache.id.in_(ids),
                        CommuteRouteCache.user_id == batch.user_id,
                        CommuteRouteCache.task_id == batch.task_id,
                        CommuteRouteCache.preference_revision
                        == batch.preference_revision,
                        CommuteRouteCache.destination_id == batch.destination_id,
                        CommuteRouteCache.stale.is_(False),
                        CommuteRouteCache.expires_at > _now(),
                    )
                ).all()
                if len(fresh) != len(set(ids)):
                    return False
        latest_id = self.session.scalar(
            select(AdvisorRouteBatch.id)
            .where(
                AdvisorRouteBatch.task_id == batch.task_id,
                AdvisorRouteBatch.user_id == batch.user_id,
                AdvisorRouteBatch.preference_revision == batch.preference_revision,
            )
            .order_by(AdvisorRouteBatch.created_at.desc(), AdvisorRouteBatch.id.desc())
            .limit(1)
        )
        if latest_id != batch.id:
            return False
        destination = self.session.scalar(
            select(CommuteDestination).where(
                CommuteDestination.id == batch.destination_id,
                CommuteDestination.user_id == batch.user_id,
                CommuteDestination.is_current.is_(True),
                CommuteDestination.expires_at > _now(),
                CommuteDestination.revision == batch.destination_revision,
                CommuteDestination.ambiguous.is_(False),
                CommuteDestination.latitude.is_not(None),
                CommuteDestination.longitude.is_not(None),
            )
        )
        if destination is not None and batch.query.get("destination_fact") != {
            "latitude": f"{float(destination.latitude):.6f}",
            "longitude": f"{float(destination.longitude):.6f}",
            "provider_version": destination.provider_version,
        }:
            return False
        if (
            destination is None
            or _projection_metadata(self.session).catalog_revision
            != batch.catalog_revision
        ):
            return False
        ids = [UUID(raw_id) for raw_id in batch.pool]
        observations = dict(
            self.session.execute(
                select(
                    ListingSearchDocument.listing_id,
                    ListingSearchDocument.observation_id,
                ).where(ListingSearchDocument.listing_id.in_(ids))
            ).all()
        )
        origins = dict(
            self.session.execute(
                select(Listing.id, PropertyGeoFact)
                .join(Unit, Listing.unit_id == Unit.id)
                .join(PropertyGeoFact, PropertyGeoFact.property_id == Unit.property_id)
                .where(Listing.id.in_(ids), precise_geo_predicate())
            ).all()
        )
        for raw_id, expected in batch.pool.items():
            key = UUID(raw_id)
            if (
                str(observations.get(key)) != expected["observation_id"]
                or (str(origins[key].id) if key in origins else None)
                != expected["origin_id"]
                or _geo_identity(origins.get(key)) != expected["origin_evidence"]
            ):
                return False
        return True

    def progress(self, batch):
        rows = self.session.scalars(
            select(AdvisorEnrichmentOutbox).where(
                AdvisorEnrichmentOutbox.batch_id == batch.id
            )
        ).all()
        valid = self.fence(batch) if batch.status != "failed" else True
        status = batch.status if valid else "stale"
        result = {
            "id": str(batch.id),
            "status": status,
            "preference_revision": batch.preference_revision,
            "feedback_revision": batch.query.get("feedback_revision", 0),
            "requested_candidates": len(rows),
            "completed_candidates": sum(r.status == "succeeded" for r in rows),
            "failed_candidates": sum(r.status == "failed" for r in rows),
            "created_at": batch.created_at,
            "expires_at": batch.expires_at,
            "failure_code": batch.failure_code if valid else "ROUTE.REVISION_STALE",
            "query": {
                key: batch.query[key]
                for key in (
                    "mode",
                    "time_semantics",
                    "travel_at",
                    "timezone",
                    "max_walk_distance_m",
                    "max_transfers",
                )
            } | {"estimate_basis": batch.query.get("estimate_basis", "explicit")},
            "recommendation": None,
            "routes": [],
        }
        if status == "completed" and batch.snapshot_id:
            from api.persistence.models import RentalRecommendationSnapshot
            from api.services.media import restore_recommendation_media

            snapshot = self.session.get(RentalRecommendationSnapshot, batch.snapshot_id)
            if snapshot:
                result["recommendation"] = restore_recommendation_media(
                    self.session, snapshot.response_payload
                )
        for row in rows:
            cache = (
                self.session.get(CommuteRouteCache, row.cache_id)
                if row.cache_id
                else None
            )
            if valid and cache and not cache.stale and cache.expires_at > _now():
                result["routes"].append(
                    CommuteService._cache_payload(cache, cache_hit=True)
                )
        return result

    def claim(self, *, worker_id: str, kinds=("route",)):
        if "route" in kinds and not (
            worker_id == settings.ROUTE_WORKER_ID
            or worker_id.startswith(settings.ROUTE_WORKER_ID + ":")
        ):
            raise CommuteConflictError("dedicated route-worker identity required")
        now = _now()
        row = self.session.scalar(
            select(AdvisorEnrichmentOutbox)
            .where(
                AdvisorEnrichmentOutbox.kind.in_(kinds),
                AdvisorEnrichmentOutbox.status.in_(("queued", "running")),
                AdvisorEnrichmentOutbox.available_at <= now,
                or_(
                    AdvisorEnrichmentOutbox.lease_expires_at.is_(None),
                    AdvisorEnrichmentOutbox.lease_expires_at <= now,
                ),
            )
            .order_by(
                AdvisorEnrichmentOutbox.available_at, AdvisorEnrichmentOutbox.created_at
            )
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if row is None:
            return None
        if row.attempts >= 3:
            row.status, row.last_error_code = "failed", "ROUTE.LEASE_ATTEMPTS_EXHAUSTED"
            row.updated_at = now
            if row.batch_id:
                self.finish_batch(row.batch_id)
            return None
        row.status, row.lease_owner = "running", worker_id
        row.lease_expires_at, row.updated_at = now + timedelta(seconds=30), now
        row.attempts += 1
        self.session.flush()
        return row.id

    def finish_batch(self, batch_id):
        from api.commute.advisor_evaluation import apply_route_evidence
        from api.persistence.models import RentalWorkflowRun
        from api.services.recommendations import RecommendationService
        from api.services.rental_advisor import choose_decision

        batch = self.session.scalar(
            select(AdvisorRouteBatch)
            .where(AdvisorRouteBatch.id == batch_id)
            .with_for_update()
        )
        if batch is None or batch.status in {"completed", "failed", "stale"}:
            return
        rows = self.session.scalars(
            select(AdvisorEnrichmentOutbox).where(
                AdvisorEnrichmentOutbox.batch_id == batch_id
            )
        ).all()
        workflow = RentalWorkflowService(self.session)
        run = self.session.get(RentalWorkflowRun, batch.workflow_run_id)
        if not self.fence(batch, lock=True):
            batch.status, batch.failure_code = "stale", "ROUTE.REVISION_STALE"
            for row in rows:
                if row.status in {"queued", "running"}:
                    row.status, row.last_error_code = "stale", "ROUTE.REVISION_STALE"
            workflow.append_event(
                run,
                "route.batch.stale_rejected",
                {"policy_version": ROUTE_ADVISOR_VERSION},
            )
            workflow.fail_run(run, code=batch.failure_code, retryable=False)
            return
        if any(row.status in {"queued", "running"} for row in rows):
            batch.status = "running"
            return
        routes = {}
        for row in rows:
            cache = (
                self.session.get(CommuteRouteCache, row.cache_id)
                if row.cache_id
                else None
            )
            if (
                row.status == "succeeded"
                and cache
                and not cache.stale
                and cache.expires_at > _now()
            ):
                routes[cache.listing_id] = cache
        if not routes:
            batch.status = "failed"
            batch.failure_code = next(
                (row.last_error_code for row in rows if row.last_error_code),
                "ROUTE.EVIDENCE_UNAVAILABLE",
            )
            workflow.fail_run(run, code=batch.failure_code, retryable=False)
            return
        task = CommuteService(self.session)._owned_task(
            batch.user_id, batch.task_id, lock=True
        )
        state = PreferenceState.model_validate(task.preference_state or {})
        request = search_request_for_preferences(state)
        current = search_listings(self.session, request, excluded_listing_ids=state.consultation.listing_feedback.rejected_listing_ids)
        # Never introduce newly discovered candidates on an asynchronous completion.
        current = current.model_copy(
            update={
                "listings": tuple(
                    item
                    for item in current.listings
                    if str(item.listing_id) in batch.pool
                )
            }
        )
        ranked = apply_route_evidence(state, current, routes, estimated=batch.query.get("estimate_basis", "explicit") != "explicit")
        decision = choose_decision(
            state,
            "",
            ranked,
            recent_messages=RentalPreferenceService(self.session).context_messages(user_id=batch.user_id, task_id=batch.task_id),
            model_status="not_called",
            extraction_status="model",
            continue_preview=True,
        )
        workflow.transition(
            run, WorkflowPhase.COMPARING, reason="private_route_evidence_fenced"
        )
        experience = RecommendationService(self.session).build_and_store(
            user_id=batch.user_id,
            task_id=batch.task_id,
            workflow_run_id=run.id,
            state=state,
            search_request=request,
            search_result=ranked,
            advisor=decision,
            route_context={
                "batch_id": str(batch.id),
                "cache_ids": [str(route.id) for route in routes.values()],
            },
        )
        batch.snapshot_id, batch.status = experience.binding.snapshot_id, "completed"
        workflow.append_event(
            run,
            "route.batch.reranked",
            {
                "policy_version": ROUTE_ADVISOR_VERSION,
                "internal_pool_count": len(batch.pool),
                "verified_route_count": len(routes),
                "disclosed_candidates": experience.candidate_count,
            },
        )
        workflow.transition(
            run, WorkflowPhase.RESPONDING, reason="route_snapshot_prepared"
        )
        workflow.complete_run(
            run,
            response_payload={"recommendation_snapshot_id": str(batch.snapshot_id)},
            resulting_preference_revision=batch.preference_revision,
        )


def run_route_outbox_once(*, bind=None, provider=None, worker_id=None):
    """One bounded provider request, outside claim/finalize transactions."""
    from api.commute.domain import CommuteBatchRequest
    from api.commute.providers import OneMapRouteProvider, RouteProviderError
    from api.persistence.session import engine
    from api.services.route_budget import BudgetedRouteProvider, RouteConcurrencyError

    active_bind = bind if bind is not None else engine
    active_worker = worker_id or settings.ROUTE_WORKER_ID
    with Session(active_bind) as session, session.begin():
        item_id = AdvisorRouteService(session).claim(worker_id=active_worker)
    if item_id is None:
        return False
    cache_id, cache_hit, error = None, False, None
    try:
        with Session(active_bind) as session:
            service = AdvisorRouteService(session)
            item = session.get(AdvisorEnrichmentOutbox, item_id)
            if item is None:
                return True
            batch = session.get(AdvisorRouteBatch, item.batch_id)
            if (
                item.lease_owner != active_worker
                or item.lease_expires_at <= _now()
                or not service.fence(batch)
            ):
                raise CommuteConflictError("route outbox context became stale")
            if not batch.pool[str(item.listing_id)]["origin_id"]:
                raise RouteOriginUnresolvedError(
                    "route origin has no current precise evidence"
                )
            parameters = {
                key: batch.query[key]
                for key in CommuteBatchRequest.model_fields
                if key in batch.query
            }
            request = CommuteBatchRequest.model_validate(
                parameters
                | {"listing_ids": [str(item.listing_id)], "max_provider_calls": 1}
            )
            active_provider = provider or OneMapRouteProvider(
                settings.ONEMAP_ROUTE_TOKEN,
                timeout_seconds=min(settings.ONEMAP_ROUTE_TIMEOUT_SECONDS, 8.0),
            )
            if (
                active_provider.name != batch.query["provider"]
                or active_provider.version != batch.query["provider_version"]
            ):
                raise CommuteConflictError("route provider/version changed")
            bounded = BudgetedRouteProvider(
                active_provider,
                bind=active_bind,
                user_id=batch.user_id,
                task_id=batch.task_id,
                item_id=item.id,
            )
            try:
                result = CommuteService(session).calculate_batch(
                    user_id=batch.user_id, request=request, provider=bounded
                )
                row = result["results"][0]
                if row["status"] not in {"available", "unavailable"}:
                    raise CommuteConflictError("route remains unverified")
                cache_hit = bool(row["cache_hit"])
                cache_id = UUID(row["cache_id"])
                session.commit()
            except RouteProviderError:
                session.commit()  # Operational circuit evidence survives; no fabricated route.
                raise
    except Exception as exc:  # noqa: BLE001
        error = exc
    with Session(active_bind) as session, session.begin():
        item = session.scalar(
            select(AdvisorEnrichmentOutbox)
            .where(AdvisorEnrichmentOutbox.id == item_id)
            .with_for_update()
        )
        if item is None:
            return True
        batch = session.get(AdvisorRouteBatch, item.batch_id)
        if (
            item.status != "running"
            or item.lease_owner != active_worker
            or item.lease_expires_at <= _now()
        ):
            if cache_id:
                cache = session.get(CommuteRouteCache, cache_id)
                cache.stale, cache.status = True, "stale"
            return True
        item.lease_owner, item.lease_expires_at, item.updated_at = None, None, _now()
        if not AdvisorRouteService(session).fence(batch):
            item.status, item.last_error_code = "stale", "ROUTE.REVISION_STALE"
            if cache_id:
                cache = session.get(CommuteRouteCache, cache_id)
                cache.stale, cache.status = True, "stale"
        elif error:
            item.last_error_code = getattr(error, "code", "ROUTE.PROVIDER_UNAVAILABLE")
            if isinstance(error, RouteConcurrencyError):
                item.attempts -= 1
            if getattr(error, "retryable", False) and item.attempts < 3:
                item.status, item.available_at = (
                    "queued",
                    _now() + timedelta(seconds=2 ** max(1, item.attempts)),
                )
            else:
                item.status = "failed"
        else:
            item.status, item.cache_id = "succeeded", cache_id
            item.payload = {"cache_hit": cache_hit}
        AdvisorRouteService(session).finish_batch(item.batch_id)
    return True

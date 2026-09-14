from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from api.commute.domain import (
    CommuteBatchRequest,
    Coordinate,
    RouteQuery,
    route_cache_key,
)
from api.commute.providers import (
    RouteProvider,
    RouteProviderError,
    RouteProviderNoRouteError,
)
from api.config import settings
from api.enrichment.providers import AddressProvider
from api.persistence.models import (
    CommuteDestination,
    CommuteRouteCache,
    Listing,
    PropertyGeoFact,
    RouteProviderHealth,
    Unit,
    UserTask,
)

PRIVATE_RETENTION = timedelta(days=30)
FAILURE_THRESHOLD = 3
CIRCUIT_COOLDOWN = timedelta(minutes=1)


class CommuteError(RuntimeError):
    code = "ROUTE.ERROR"


class CommuteNotFoundError(CommuteError):
    code = "ROUTE.NOT_FOUND"


class CommuteConflictError(CommuteError):
    code = "ROUTE.CONFLICT"


class DestinationAmbiguousError(CommuteConflictError):
    code = "ROUTE.DESTINATION_AMBIGUOUS"


class PreferenceRevisionStaleError(CommuteConflictError):
    code = "ROUTE.PREFERENCE_REVISION_STALE"


class RouteCircuitOpenError(CommuteError):
    code = "ROUTE.CIRCUIT_OPEN"


def _now() -> datetime:
    return datetime.now(UTC)


class CommuteService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def resolve_destination(
        self,
        *,
        user_id: str,
        task_id: uuid.UUID,
        kind: str,
        raw_text: str,
        preference_revision: int,
        provider: AddressProvider,
    ) -> CommuteDestination:
        task = self._owned_task(user_id, task_id, lock=True)
        self._require_revision(task, preference_revision)
        resolution = provider.resolve(raw_text)
        current = self.session.scalar(
            select(CommuteDestination)
            .where(
                CommuteDestination.task_id == task_id,
                CommuteDestination.kind == kind,
                CommuteDestination.is_current.is_(True),
            )
            .with_for_update()
        )
        revision = (current.revision if current else 0) + 1
        if current:
            current.is_current = False
            self.session.execute(
                update(CommuteRouteCache)
                .where(CommuteRouteCache.destination_id == current.id)
                .values(stale=True, status="stale")
            )
        destination = CommuteDestination(
            task_id=task_id,
            user_id=user_id,
            kind=kind,
            revision=revision,
            source_preference_revision=preference_revision,
            raw_text=raw_text.strip(),
            standardized_address=resolution.standardized_address,
            postal_code=resolution.postal_code,
            latitude=resolution.latitude,
            longitude=resolution.longitude,
            precision=resolution.precision,
            ambiguous=resolution.ambiguous,
            candidates=[item.model_dump(mode="json") for item in resolution.candidates],
            provider=resolution.provider,
            provider_version=resolution.provider_version,
            confirmed_by_user=False,
            resolved_at=_now(),
            expires_at=_now() + timedelta(days=30),
            purge_after=_now() + PRIVATE_RETENTION,
        )
        self.session.add(destination)
        self.session.flush()
        return destination

    def confirm_destination(
        self,
        *,
        user_id: str,
        destination_id: uuid.UUID,
        candidate_index: int,
        preference_revision: int,
    ) -> CommuteDestination:
        current = self.session.scalar(
            select(CommuteDestination)
            .where(
                CommuteDestination.id == destination_id,
                CommuteDestination.user_id == user_id,
                CommuteDestination.is_current.is_(True),
            )
            .with_for_update()
        )
        if current is None:
            raise CommuteNotFoundError
        task = self._owned_task(user_id, current.task_id, lock=True)
        self._require_revision(task, preference_revision)
        try:
            candidate = current.candidates[candidate_index]
        except IndexError as exc:
            raise CommuteConflictError("candidate no longer exists") from exc
        current.is_current = False
        self.session.execute(
            update(CommuteRouteCache)
            .where(CommuteRouteCache.destination_id == current.id)
            .values(stale=True, status="stale")
        )
        confirmed = CommuteDestination(
            task_id=current.task_id,
            user_id=user_id,
            kind=current.kind,
            revision=current.revision + 1,
            source_preference_revision=preference_revision,
            raw_text=current.raw_text,
            standardized_address=candidate["address"],
            postal_code=candidate.get("postal_code"),
            latitude=Decimal(str(candidate["latitude"])),
            longitude=Decimal(str(candidate["longitude"])),
            precision="manual",
            ambiguous=False,
            candidates=current.candidates,
            provider=current.provider,
            provider_version=current.provider_version,
            confirmed_by_user=True,
            resolved_at=_now(),
            expires_at=_now() + timedelta(days=30),
            purge_after=_now() + PRIVATE_RETENTION,
        )
        self.session.add(confirmed)
        self.session.flush()
        return confirmed

    def current_destinations(
        self, *, user_id: str, task_id: uuid.UUID
    ) -> list[CommuteDestination]:
        self._owned_task(user_id, task_id)
        return list(
            self.session.scalars(
                select(CommuteDestination)
                .where(
                    CommuteDestination.user_id == user_id,
                    CommuteDestination.task_id == task_id,
                    CommuteDestination.is_current.is_(True),
                )
                .order_by(CommuteDestination.kind)
            ).all()
        )

    def require_route_destination(
        self,
        *,
        user_id: str,
        task_id: uuid.UUID,
        destination_id: uuid.UUID,
        preference_revision: int,
    ) -> CommuteDestination:
        task = self._owned_task(user_id, task_id)
        self._require_revision(task, preference_revision)
        destination = self.session.scalar(
            select(CommuteDestination).where(
                CommuteDestination.id == destination_id,
                CommuteDestination.task_id == task_id,
                CommuteDestination.user_id == user_id,
                CommuteDestination.is_current.is_(True),
            )
        )
        if destination is None:
            raise CommuteNotFoundError
        if (
            destination.ambiguous
            or destination.latitude is None
            or destination.longitude is None
        ):
            raise DestinationAmbiguousError
        return destination

    def calculate_batch(
        self,
        *,
        user_id: str,
        request: CommuteBatchRequest,
        provider: RouteProvider,
    ) -> dict[str, object]:
        task_id = uuid.UUID(request.task_id)
        task = self._owned_task(user_id, task_id)
        self._require_revision(task, request.preference_revision)
        destination = self.require_route_destination(
            user_id=user_id,
            task_id=task_id,
            destination_id=uuid.UUID(request.destination_id),
            preference_revision=request.preference_revision,
        )
        self._require_circuit(provider.name)
        results: list[dict[str, object]] = []
        calls = 0
        for raw_listing_id in request.listing_ids:
            listing_id = uuid.UUID(raw_listing_id)
            origin = self._origin(listing_id)
            if origin is None:
                results.append(
                    {"listing_id": raw_listing_id, "status": "origin_unresolved"}
                )
                continue
            query = RouteQuery(
                origin=Coordinate(
                    latitude=float(origin.latitude), longitude=float(origin.longitude)
                ),
                destination=Coordinate(
                    latitude=float(destination.latitude),
                    longitude=float(destination.longitude),
                ),
                mode=request.mode,
                time_semantics=request.time_semantics,
                travel_at=request.travel_at,
                timezone=request.timezone,
                max_walk_distance_m=request.max_walk_distance_m,
                max_transfers=request.max_transfers,
            )
            cache_key = self._tenant_cache_key(
                user_id, task_id, destination.id, listing_id, query, provider
            )
            cached = self.session.scalar(
                select(CommuteRouteCache).where(
                    CommuteRouteCache.cache_key == cache_key,
                    CommuteRouteCache.user_id == user_id,
                    CommuteRouteCache.stale.is_(False),
                    CommuteRouteCache.expires_at > _now(),
                )
            )
            if cached:
                results.append(self._cache_payload(cached, cache_hit=True))
                continue
            if calls >= request.max_provider_calls:
                results.append(
                    {"listing_id": raw_listing_id, "status": "budget_deferred"}
                )
                continue
            calls += 1
            try:
                route = provider.calculate(query)
                self._provider_success(provider.name)
                itinerary = route.itineraries[0]
                cache = CommuteRouteCache(
                    user_id=user_id,
                    task_id=task_id,
                    listing_id=listing_id,
                    destination_id=destination.id,
                    origin_geo_fact_id=origin.id,
                    preference_revision=request.preference_revision,
                    cache_key=cache_key,
                    provider=provider.name,
                    provider_version=provider.version,
                    mode=request.mode.value,
                    time_semantics=request.time_semantics.value,
                    travel_at=request.travel_at,
                    timezone=request.timezone,
                    max_walk_distance_m=request.max_walk_distance_m,
                    max_transfers=request.max_transfers,
                    status="available",
                    total_seconds=itinerary.total_seconds,
                    total_distance_meters=itinerary.total_distance_meters,
                    walking_seconds=itinerary.walking_seconds,
                    transfers=itinerary.transfers,
                    legs=[item.model_dump(mode="json") for item in itinerary.legs],
                    evidence={
                        **route.evidence,
                        "queried_at": route.queried_at.isoformat(),
                    },
                    request_id=route.request_id,
                    queried_at=route.queried_at,
                    expires_at=route.queried_at
                    + timedelta(seconds=settings.ROUTE_CACHE_TTL_SECONDS),
                    purge_after=route.queried_at + PRIVATE_RETENTION,
                    stale=False,
                )
                self.session.add(cache)
                self.session.flush()
                results.append(self._cache_payload(cache, cache_hit=False))
            except RouteProviderNoRouteError as exc:
                self._provider_success(provider.name)
                queried_at = _now()
                cache = CommuteRouteCache(
                    user_id=user_id,
                    task_id=task_id,
                    listing_id=listing_id,
                    destination_id=destination.id,
                    origin_geo_fact_id=origin.id,
                    preference_revision=request.preference_revision,
                    cache_key=cache_key,
                    provider=provider.name,
                    provider_version=provider.version,
                    mode=request.mode.value,
                    time_semantics=request.time_semantics.value,
                    travel_at=request.travel_at,
                    timezone=request.timezone,
                    max_walk_distance_m=request.max_walk_distance_m,
                    max_transfers=request.max_transfers,
                    status="unavailable",
                    legs=[],
                    evidence={"queried_at": queried_at.isoformat()},
                    queried_at=queried_at,
                    expires_at=queried_at
                    + timedelta(seconds=settings.ROUTE_CACHE_TTL_SECONDS),
                    purge_after=queried_at + PRIVATE_RETENTION,
                    stale=False,
                    failure_code=exc.code,
                )
                self.session.add(cache)
                self.session.flush()
                results.append(self._cache_payload(cache, cache_hit=False))
            except RouteProviderError as exc:
                self._provider_failure(provider.name, exc.code)
                raise
        return {
            "task_id": str(task_id),
            "preference_revision": request.preference_revision,
            "destination_id": str(destination.id),
            "provider": provider.name,
            "provider_version": provider.version,
            "provider_calls": calls,
            "results": results,
            "global_best_claimed": False,
        }

    def list_routes(
        self, *, user_id: str, task_id: uuid.UUID
    ) -> list[dict[str, object]]:
        task = self._owned_task(user_id, task_id)
        rows = self.session.scalars(
            select(CommuteRouteCache)
            .where(
                CommuteRouteCache.user_id == user_id,
                CommuteRouteCache.task_id == task_id,
                CommuteRouteCache.preference_revision == task.preference_revision,
                CommuteRouteCache.stale.is_(False),
            )
            .order_by(CommuteRouteCache.queried_at.desc())
            .limit(100)
        ).all()
        return [self._cache_payload(row, cache_hit=True) for row in rows]

    def mark_revision_stale(
        self, *, task_id: uuid.UUID, preference_revision: int
    ) -> int:
        return (
            self.session.execute(
                update(CommuteRouteCache)
                .where(
                    CommuteRouteCache.task_id == task_id,
                    CommuteRouteCache.preference_revision == preference_revision,
                )
                .values(stale=True, status="stale")
            ).rowcount
            or 0
        )

    def purge_private_data(self, *, now: datetime | None = None) -> dict[str, int]:
        cutoff = now or _now()
        routes = (
            self.session.execute(
                delete(CommuteRouteCache).where(CommuteRouteCache.purge_after <= cutoff)
            ).rowcount
            or 0
        )
        destinations = (
            self.session.execute(
                delete(CommuteDestination).where(
                    CommuteDestination.purge_after <= cutoff
                )
            ).rowcount
            or 0
        )
        return {"routes": routes, "destinations": destinations}

    def _owned_task(
        self, user_id: str, task_id: uuid.UUID, *, lock: bool = False
    ) -> UserTask:
        statement = select(UserTask).where(
            UserTask.id == task_id, UserTask.user_id == user_id
        )
        if lock:
            statement = statement.with_for_update()
        task = self.session.scalar(statement)
        if task is None:
            raise CommuteNotFoundError
        return task

    @staticmethod
    def _require_revision(task: UserTask, revision: int) -> None:
        if task.preference_revision != revision:
            raise PreferenceRevisionStaleError

    def _origin(self, listing_id: uuid.UUID) -> PropertyGeoFact | None:
        return self.session.scalar(
            select(PropertyGeoFact)
            .join(Unit, Unit.property_id == PropertyGeoFact.property_id)
            .join(Listing, Listing.unit_id == Unit.id)
            .where(
                Listing.id == listing_id,
                Listing.publication_status == "published",
                PropertyGeoFact.is_current.is_(True),
                PropertyGeoFact.ambiguous.is_(False),
                PropertyGeoFact.latitude.is_not(None),
            )
        )

    @staticmethod
    def _tenant_cache_key(
        user_id: str,
        task_id: uuid.UUID,
        destination_id: uuid.UUID,
        listing_id: uuid.UUID,
        query: RouteQuery,
        provider: RouteProvider,
    ) -> str:
        base = route_cache_key(
            query, provider=provider.name, provider_version=provider.version
        )
        return hashlib.sha256(
            f"{user_id}|{task_id}|{destination_id}|{listing_id}|{base}".encode()
        ).hexdigest()

    def _require_circuit(self, provider: str) -> None:
        health = self.session.get(RouteProviderHealth, provider)
        if health and health.circuit_open_until and health.circuit_open_until > _now():
            raise RouteCircuitOpenError

    def _provider_success(self, provider: str) -> None:
        health = self.session.get(RouteProviderHealth, provider)
        if health is None:
            health = RouteProviderHealth(provider=provider)
            self.session.add(health)
        health.consecutive_failures = 0
        health.circuit_open_until = None
        health.last_error_code = None

    def _provider_failure(self, provider: str, code: str) -> None:
        health = self.session.get(RouteProviderHealth, provider)
        if health is None:
            health = RouteProviderHealth(provider=provider)
            self.session.add(health)
        health.consecutive_failures += 1
        health.last_error_code = code
        if health.consecutive_failures >= FAILURE_THRESHOLD:
            health.circuit_open_until = _now() + CIRCUIT_COOLDOWN

    @staticmethod
    def _cache_payload(row: CommuteRouteCache, *, cache_hit: bool) -> dict[str, object]:
        return {
            "listing_id": str(row.listing_id),
            "status": row.status,
            "mode": row.mode,
            "time_semantics": row.time_semantics,
            "total_seconds": row.total_seconds,
            "total_minutes": round(row.total_seconds / 60)
            if row.total_seconds is not None
            else None,
            "walking_seconds": row.walking_seconds,
            "transfers": row.transfers,
            "legs": list(row.legs or []),
            "provider": row.provider,
            "provider_version": row.provider_version,
            "queried_at": row.queried_at.isoformat(),
            "expires_at": row.expires_at.isoformat(),
            "stale": row.stale,
            "failure_code": row.failure_code,
            "cache_hit": cache_hit,
        }

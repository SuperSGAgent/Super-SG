"""Durable reservations before network I/O. No caller-supplied cost/budget values."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from api.commute.providers import RouteProviderConfigurationError, RouteProviderError
from api.config import settings
from api.persistence.models import RouteProviderCall, RouteProviderHealth


class RouteBudgetError(RouteProviderError):
    code = "ROUTE.CALL_BUDGET_EXHAUSTED"
    retryable = False


class RouteConcurrencyError(RouteProviderError):
    code = "ROUTE.CONCURRENCY_LIMIT"


class BudgetedRouteProvider:
    def __init__(
        self,
        provider,
        *,
        bind,
        user_id: str,
        task_id: UUID,
        item_id: UUID | None = None,
        cache_enabled: bool = False,
    ):
        self.provider = provider
        self.cache_enabled = cache_enabled
        self.provider_calls = 0
        self.last_cache_hit = False
        self.name, self.version = provider.name, provider.version
        self.bind, self.user_id, self.task_id, self.item_id = (
            bind,
            user_id,
            task_id,
            item_id,
        )

    def calculate(self, query):
        from api.services.comparison_deadline import (
            current_deadline,
            work_checkpoint,
        )
        work_checkpoint()
        scoped = current_deadline() is not None
        if not settings.ROUTE_PROVIDER_ENABLED or (hasattr(self.provider,"token") and not self.provider.token):
            raise RouteProviderConfigurationError
        if not self.cache_enabled:
            if not scoped:
                self.provider_calls += 1
            return self._calculate_uncached(query)
        import hashlib

        from api.commute.domain import RouteResult
        from api.services.provider_cache import OwnedResultCache, ProviderCacheBusy
        auth = hashlib.sha256(getattr(self.provider,"token","").encode()).hexdigest()
        cache = OwnedResultCache(self.bind,self.user_id,"route:"+self.name+":"+self.version+":"+auth)
        try:
            return cache.get(query.model_dump(mode="json"),lambda:self._calculate_uncached(query),model=RouteResult,
                ttl_seconds=900,usable=lambda r,now:r.status=="available" and bool(r.itineraries)
                and now-timedelta(minutes=15)<r.queried_at<=now+timedelta(seconds=30))
        except ProviderCacheBusy:
            raise RouteConcurrencyError("cache_in_flight") from None
        finally:
            if not scoped:
                self.provider_calls += cache.provider_calls
            self.last_cache_hit = cache.last_hit

    def _calculate_uncached(self, query):
        from api.services.comparison_deadline import (
            bound_session,
            checkpoint,
            current_deadline,
            work_checkpoint,
        )
        work_checkpoint()
        if not settings.ROUTE_PROVIDER_ENABLED or (
            hasattr(self.provider, "token") and not self.provider.token
        ):
            raise RouteProviderConfigurationError
        now = datetime.now(UTC)
        local = now.astimezone(ZoneInfo("Asia/Singapore"))
        with Session(self.bind) as session, session.begin():
            bound_session(session)
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:provider))"),
                {"provider": "route-budget:" + self.name},
            )
            health = session.get(RouteProviderHealth, self.name)
            if health is None:
                health = RouteProviderHealth(
                    provider=self.name, consecutive_failures=0, call_budget_state={}
                )
                session.add(health)
            if health.circuit_open_until and health.circuit_open_until > now:
                raise RouteConcurrencyError("circuit_open")
            task_count = (
                session.scalar(
                    select(func.count())
                    .select_from(RouteProviderCall)
                    .where(RouteProviderCall.task_id == self.task_id)
                )
                or 0
            )
            state = dict(health.call_budget_state or {})
            day, month = local.date().isoformat(), local.strftime("%Y-%m")
            day_used = int(state.get("day_count", 0)) if state.get("day") == day else 0
            month_used = (
                int(state.get("month_count", 0)) if state.get("month") == month else 0
            )
            if (
                (settings.ROUTE_TASK_CALL_BUDGET is not None
                 and task_count >= settings.ROUTE_TASK_CALL_BUDGET)
                or (settings.ROUTE_DAY_CALL_BUDGET is not None
                    and day_used >= settings.ROUTE_DAY_CALL_BUDGET)
                or (settings.ROUTE_MONTH_CALL_BUDGET is not None
                    and month_used >= settings.ROUTE_MONTH_CALL_BUDGET)
            ):
                raise RouteBudgetError
            active = (
                session.scalar(
                    select(func.count())
                    .select_from(RouteProviderCall)
                    .where(
                        RouteProviderCall.provider == self.name,
                        RouteProviderCall.status == "reserved",
                        RouteProviderCall.lease_expires_at > now,
                    )
                )
                or 0
            )
            if active >= min(2, settings.ROUTE_MAX_CONCURRENT_CALLS):
                raise RouteConcurrencyError
            health.call_budget_state = {
                "day": day,
                "month": month,
                "day_count": day_used + 1,
                "month_count": month_used + 1,
            }
            call = RouteProviderCall(
                provider=self.name,
                user_id=self.user_id,
                task_id=self.task_id,
                item_id=self.item_id,
                status="reserved",
                reserved_at=now,
                lease_expires_at=now + timedelta(seconds=30),
            )
            session.add(call)
            session.flush()
            call_id = call.id
        started = time.monotonic()
        status, reason = "succeeded", None
        try:
            work_checkpoint()
            if current_deadline() is not None:
                self.provider_calls += 1
            result = self.provider.calculate(query)
            work_checkpoint()
            if result.status != "available" or not result.itineraries:
                from api.commute.providers import RouteProviderMalformedError

                raise RouteProviderMalformedError("unexpected_unavailable_result")
            return result
        except RouteProviderError as error:
            from api.commute.providers import RouteProviderNoRouteError

            status = (
                "no_route" if isinstance(error, RouteProviderNoRouteError) else "failed"
            )
            reason = error.code
            raise
        except Exception:
            status, reason = "failed", "ROUTE.PROVIDER_UNAVAILABLE"
            raise
        finally:
            with Session(self.bind) as session, session.begin():
                bound_session(session)  # Same original D, never a new cleanup deadline.
                call = session.get(RouteProviderCall, call_id)
                if call:
                    call.finished_at = datetime.now(UTC)
                    call.latency_ms = round((time.monotonic() - started) * 1000)
                    call.status, call.reason_code = status, reason
                    session.flush()
                    checkpoint(control=False)

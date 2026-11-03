"""Bounded sequential coverage; reuse observations only inside this owned request."""
from math import isfinite
from time import monotonic

from api.commute.providers import RouteProviderAuthenticationError, RouteProviderError
from api.enrichment.providers import (
    AddressProviderAuthenticationError,
    AddressProviderError,
)


class MemoProvider:
    def __init__(self, provider, method):
        self.provider, self.method, self.cache = provider, method, {}
        self.provider_calls = 0
        self.last_cache_hit = False
        self.terminal_failure = None
        self.name = getattr(provider, "name", None)
        self.version = getattr(provider, "version", None)

    def resolve(self, query):
        from api.services.comparison_deadline import checkpoint, current_deadline
        checkpoint()
        if self.terminal_failure is not None:
            raise self.terminal_failure
        if current_deadline() is not None:
            try:
                result = self.provider.resolve(query)
                checkpoint()
                return result
            except AddressProviderAuthenticationError as exc:
                self.terminal_failure = exc
                raise
        if query not in self.cache:
            self.cache[query] = self.provider.resolve(query)
        return self.cache[query]

    def calculate(self, query):
        from api.services.comparison_deadline import checkpoint, current_deadline
        checkpoint()
        if self.terminal_failure is not None:
            raise self.terminal_failure
        if current_deadline() is not None:
            # Preserve original owned cache expiry; do not memo-renew evidence.
            before = getattr(self.provider, "provider_calls", 0)
            try:
                value = self.provider.calculate(query)
                checkpoint()
                return value
            except RouteProviderAuthenticationError as exc:
                self.terminal_failure = exc
                raise
            finally:
                self.provider_calls += getattr(self.provider, "provider_calls", before + 1) - before
                self.last_cache_hit = getattr(self.provider, "last_cache_hit", False)
        if self.terminal_failure is not None:
            raise self.terminal_failure
        key = query.model_dump_json()
        self.last_cache_hit = key in self.cache
        if key not in self.cache:
            before = getattr(self.provider,"provider_calls",0)
            try:
                self.cache[key] = self.provider.calculate(query)
            except RouteProviderAuthenticationError as exc:
                self.terminal_failure = exc  # Request-local only, never cache failed evidence.
                raise
            finally:
                self.provider_calls += getattr(self.provider,"provider_calls",before+1) - before
                self.last_cache_hit = getattr(self.provider,"last_cache_hit",False)
        return self.cache[key]


def refinement_start_window(*providers):
    """Original configured call caps, never the deadline-clipped HTTP timeout.

    This minimum covers one address/route pair, NOT all reference resolver
    fallbacks, cache waits, fences or result validation. Unknown caps grant no
    optional start; successful cache hits may be conservatively skipped too.
    """
    from api.services.provider_cache import CachedAddressProvider
    from api.services.route_budget import BudgetedRouteProvider
    caps = []
    for provider in providers:
        # Inspect only our known transparent wrappers. In particular the
        # address cache's fallback wait setting is not an unknown provider's
        # configured HTTP cap.
        while type(provider) in (MemoProvider, CachedAddressProvider, BudgetedRouteProvider):
            provider = provider.provider
        caps.append(getattr(provider, 'timeout_seconds', None))
    if not caps or any(type(cap) not in (float, int) or not isfinite(cap) or cap <= 0 for cap in caps):
        return None
    return sum(caps)


def compare_candidates(rows, check, *, offset=0, limit=4, seconds=25, goal=None, clock=monotonic, refine=None,
                       minimum_refinement_work_seconds=0):
    if offset > len(rows):
        raise ValueError("ROUTE.COMPARISON_OFFSET_OUT_OF_RANGE")
    start = clock()
    observations = []
    blocked_reason = None
    for row in rows[offset:offset + limit]:
        # Individual calls retain their existing bounded timeouts; leave room for one.
        if clock() - start > seconds - (0 if refine is not None else 7):
            break
        from api.services.comparison_deadline import (
            ComparisonStopped,
            ComparisonWorkStopped,
            work_checkpoint,
        )
        try:
            work_checkpoint()
        except ComparisonStopped as exc:
            blocked_reason = exc.code
            break  # Nothing was dispatched; do not invent an attempted child.
        try:
            value = check(row)
            work_checkpoint()
        except (AddressProviderError, RouteProviderError) as exc:
            value = {"status": "unavailable", "reason": exc.code,
                     "listing": {"listing_id": str(row.listing_id),
                                 "observation_id": str(row.observation_id)}}
        route = value.get("route", {})
        value["reference_minutes"] = route.get("comparison", {}).get("mean_minutes")
        minutes = value["reference_minutes"]
        value["reference_goal_comparison"] = ("unmeasured" if minutes is None else
            "no_goal" if goal is None else "within_reference_goal" if minutes <= goal else "over_reference_goal")
        value["hard_doorstep_compliance"] = "unknown"
        observations.append(value)
        if value.get("reason") in {"ROUTE.PROVIDER_AUTHENTICATION_FAILED", "ENRICHMENT.ADDRESS_AUTHENTICATION_FAILED", "ROUTE.COMPARISON_DEADLINE", "ROUTE.COMPARISON_WORK_DEADLINE", "ROUTE.COMPARISON_CANCELLED"}:
            blocked_reason = value["reason"]
            break  # A shared credential failure cannot be fixed by trying other homes.
    # A second reference for one home must not starve another authorized home.
    # Both passes share the caller's original absolute deadline and allowances.
    refinement_failures = []
    refinement_stop_reason = None
    if refine is not None and not blocked_reason and len(observations) == len(rows[offset:offset + limit]):
        for index, row in enumerate(rows[offset:offset + limit]):
            if clock() - start >= seconds:
                break
            try:
                work_checkpoint()
                from api.services.comparison_deadline import current_deadline
                deadline = current_deadline()
                remaining = deadline.work_remaining() if deadline is not None else max(0, seconds - (clock() - start))
                if minimum_refinement_work_seconds is None or remaining < minimum_refinement_work_seconds:
                    refinement_stop_reason = ('ROUTE.REFINEMENT_WINDOW_UNKNOWN'
                        if minimum_refinement_work_seconds is None else 'ROUTE.REFINEMENT_WINDOW_INSUFFICIENT')
                    break
                refined = refine(row)
                work_checkpoint()
            except ComparisonWorkStopped as exc:
                # Four real primary observations stay four observations. Running
                # out of optional-refinement time is not an unmeasured primary.
                refinement_stop_reason = exc.code
                break
            except (AddressProviderError, RouteProviderError) as exc:
                refinement_failures.append({"listing_id": str(row.listing_id), "reason": exc.code})
                if exc.code in {"ROUTE.PROVIDER_AUTHENTICATION_FAILED", "ENRICHMENT.ADDRESS_AUTHENTICATION_FAILED", "ROUTE.COMPARISON_DEADLINE", "ROUTE.COMPARISON_WORK_DEADLINE", "ROUTE.COMPARISON_CANCELLED"}:
                    blocked_reason = exc.code
                    break
                continue
            if refined is not None:
                minutes = refined.get("route", {}).get("comparison", {}).get("mean_minutes")
                refined["reference_minutes"] = minutes
                refined["reference_goal_comparison"] = ("unmeasured" if minutes is None else
                    "no_goal" if goal is None else "within_reference_goal" if minutes <= goal else "over_reference_goal")
                refined["hard_doorstep_compliance"] = "unknown"
                observations[index] = refined
    end = offset + len(observations)
    measured = [v["listing"]["listing_id"] for v in observations
                if v.get("verified_route") or v.get("measured_reference_route")]
    return {"status": "succeeded", "route_observations": observations, "blocked_reason": blocked_reason,
            "refinement_failures": refinement_failures,
            "refinement_stop_reason": refinement_stop_reason,
            "coverage": {"candidate_total": len(rows), "batch_offset": offset,
                         "attempted_ids": [v["listing"]["listing_id"] for v in observations],
                         "measured_ids": measured,
                         "unexamined_after_batch": len(rows) - end,
                         "earlier_batches_not_recounted": offset,
                         "complete": offset == 0 and end == len(rows)},
            "next_offset": end if end < len(rows) else None,
            "continuation": {"available": not blocked_reason and end < len(rows), "next_offset": end,
                             "reason": blocked_reason or ("no_measured_routes_in_batch" if not measured else "more_candidates_unexamined"),
                             "requires_remaining_original_budget": True},
            "ranked_reference_ids": [v["listing"]["listing_id"] for v in sorted(
                observations, key=lambda v: (v["reference_minutes"] is None, v["reference_minutes"] or 0))],
            "instruction": "Compare useful measured references, not certified doorstep matches. Failed/unexamined candidates are not unsuitable. If no routes were measured, use next_offset or show the next search page within the remaining original budget; never infer no suitable homes from this batch. Use each child source_id for numbers/itineraries; disclose remaining coverage. A refinement stop leaves alternate reference points unexamined: do not claim globally fastest/nearest or complete reference coverage."}

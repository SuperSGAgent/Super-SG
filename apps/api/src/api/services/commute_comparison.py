"""Bounded sequential coverage; reuse observations only inside this owned request."""
from time import monotonic

from api.commute.providers import RouteProviderAuthenticationError, RouteProviderError
from api.enrichment.providers import AddressProviderError


class MemoProvider:
    def __init__(self, provider, method):
        self.provider, self.method, self.cache = provider, method, {}
        self.provider_calls = 0
        self.last_cache_hit = False
        self.terminal_failure = None
        self.name = getattr(provider, "name", None)
        self.version = getattr(provider, "version", None)

    def resolve(self, query):
        if query not in self.cache:
            self.cache[query] = self.provider.resolve(query)
        return self.cache[query]

    def calculate(self, query):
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


def compare_candidates(rows, check, *, offset=0, limit=4, seconds=25, goal=None, clock=monotonic):
    if offset > len(rows):
        raise ValueError("ROUTE.COMPARISON_OFFSET_OUT_OF_RANGE")
    start = clock()
    observations = []
    blocked_reason = None
    for row in rows[offset:offset + limit]:
        # Individual calls retain their existing bounded timeouts; leave room for one.
        if clock() - start > seconds - 7:
            break
        try:
            value = check(row)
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
        if value.get("reason") == "ROUTE.PROVIDER_AUTHENTICATION_FAILED":
            blocked_reason = value["reason"]
            break  # A shared credential failure cannot be fixed by trying other homes.
    end = offset + len(observations)
    measured = [v["listing"]["listing_id"] for v in observations
                if v.get("verified_route") or v.get("measured_reference_route")]
    return {"status": "succeeded", "route_observations": observations, "blocked_reason": blocked_reason,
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
            "instruction": "Compare useful measured references, not certified doorstep matches. Failed/unexamined candidates are not unsuitable. If no routes were measured, use next_offset or show the next search page within the remaining original budget; never infer no suitable homes from this batch. Use each child source_id for numbers/itineraries; disclose remaining coverage."}

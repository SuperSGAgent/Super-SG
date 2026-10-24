"""Bounded statistics/rankings, never a synthetic route or provider prediction."""

import json
from statistics import mean, median


def compare_itineraries(itineraries):
    options = []
    seen = set()
    for index, item in enumerate(itineraries):
        seconds = item.get("total_seconds")
        if (
            not isinstance(seconds, (int, float))
            or isinstance(seconds, bool)
            or seconds <= 0
        ):
            continue
        # Exact duplicate evidence only. Different departure/wait scenarios are
        # not silently collapsed into a different measured trip.
        signature = json.dumps(item, sort_keys=True)
        if signature in seen:
            continue
        seen.add(signature)
        options.append(
            {
                "itinerary_index": index,
                "total_minutes": seconds / 60,
                "walking_minutes": item.get("walking_seconds", 0) / 60,
                "transfers": item.get("transfers", 0),
            }
        )
    if not options:
        return {
            "option_count": 0,
            "options": [],
            "median_minutes": None,
            "mean_minutes": None,
            "rankings": {},
        }
    rankings = {
        name: [o["itinerary_index"] for o in sorted(options, key=key)]
        for name, key in {
            "fastest": lambda o: (
                o["total_minutes"],
                o["transfers"],
                o["walking_minutes"],
                o["itinerary_index"],
            ),
            "fewest_transfers": lambda o: (
                o["transfers"],
                o["total_minutes"],
                o["walking_minutes"],
                o["itinerary_index"],
            ),
            "least_walking": lambda o: (
                o["walking_minutes"],
                o["total_minutes"],
                o["transfers"],
                o["itinerary_index"],
            ),
        }.items()
    }
    return {
        "policy": "route-comparison-v1",
        "scope": "available_distinct_plans_in_one_observed_query_not_global_optimum",
        "option_count": len(options),
        "options": options,
        "median_minutes": median(o["total_minutes"] for o in options),
        "mean_minutes": mean(o["total_minutes"] for o in options),
        "min_minutes": min(o["total_minutes"] for o in options),
        "max_minutes": max(o["total_minutes"] for o in options),
        "rankings": rankings,
    }


def attach_comparison(route):
    return {**route, "comparison": compare_itineraries(route.get("itineraries", []))}


def cache_itineraries(row):
    """Older private caches retained only one actual itinerary; do not invent 3."""
    actual = (getattr(row, "evidence", None) or {}).get("itineraries")
    if actual:
        return actual
    if row.status != "available" or row.total_seconds is None:
        return []
    return [
        {
            "total_seconds": row.total_seconds,
            "total_distance_meters": getattr(row, "total_distance_meters", None) or 0,
            "walking_seconds": getattr(row, "walking_seconds", None) or 0,
            "transfers": getattr(row, "transfers", None) or 0,
            "legs": list(getattr(row, "legs", None) or []),
        }
    ]

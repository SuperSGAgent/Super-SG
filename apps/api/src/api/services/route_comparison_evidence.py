"""Recompute statistics and selection from one current observed query."""

import re
from datetime import UTC, datetime

from api.commute.comparison import compare_itineraries
from api.commute.display import admissible_duration_values
from api.domain.preference_identity import state_identity


def rounded(value):
    # Metadata may retain the exact provider value while displayed prose rounds
    # to one decimal or a whole minute. All values still bind to ONE observation.
    return admissible_duration_values(value)


def measurement_values(ref, route):
    items = route.get("itineraries", [])
    if ref.kind == "route_mean":
        comparison = compare_itineraries(items)
        if comparison["option_count"] < 2:
            raise ValueError("ANSWER.MEAN_NEEDS_MULTIPLE_OPTIONS")
        if ref.metric != "total" or ref.itinerary_index is not None:
            raise ValueError("ANSWER.MEAN_IS_NOT_AN_ITINERARY")
        return rounded(comparison["mean_minutes"])
    if ref.kind == "route_median":
        comparison = compare_itineraries(items)
        if comparison["option_count"] < 2:
            raise ValueError("ANSWER.MEDIAN_NEEDS_MULTIPLE_OPTIONS")
        if ref.metric != "total" or ref.itinerary_index is not None:
            raise ValueError("ANSWER.MEDIAN_IS_NOT_AN_ITINERARY")
        if not re.search(r"中位数|中位數|\bmedian\b", ref.text, re.IGNORECASE):
            raise ValueError("ANSWER.MEDIAN_LABEL_REQUIRED")
        return rounded(comparison["median_minutes"])
    if ref.itinerary_index is not None:
        if ref.itinerary_index >= len(items):
            raise ValueError("ANSWER.MEASUREMENT_ITINERARY_NOT_RETURNED")
        item = items[ref.itinerary_index]
        seconds = item.get(
            "walking_seconds" if ref.metric == "walking" else "total_seconds"
        )
        if not isinstance(seconds, (int, float)):
            raise ValueError("ANSWER.MEASUREMENT_METRIC_NOT_RETURNED")
        return rounded(seconds / 60)
    if ref.metric != "total" or route.get("comparison"):
        raise ValueError("ANSWER.MEASUREMENT_ITINERARY_INDEX_REQUIRED")
    # Pre-comparison observations remain readable; no additional fake plans.
    values = set()
    if route.get("total_minutes") is not None:
        values.update(rounded(float(route["total_minutes"])))
    for item in items:
        if item.get("total_seconds", 0) > 0:
            values.update(rounded(item["total_seconds"] / 60))
    return values



def same_reference_measurement(left, right):
    """Two listing ledgers may legitimately refer to ONE observed station query.

    Share proof only for identical current public endpoints, source context,
    provider/time and complete returned itineraries. Listing IDs/expiry timestamps
    differ; neither becomes a property coordinate or a doorstep guarantee.
    """
    for source in (left, right):
        if (source.get("status") != "succeeded" or not source.get("measured_reference_route")
                or source.get("verified_route") or source.get("measurement_scope") != "reference_endpoints_not_property_doorstep"):
            return False
        try:
            if datetime.fromisoformat(source["route"]["expires_at"]) <= datetime.now(UTC):
                return False
        except (KeyError, ValueError, TypeError):
            return False
    for key in ("origin_reference", "destination_reference"):
        address = left.get(key, {}).get("address")
        if not address or address != right.get(key, {}).get("address"):
            return False
    for key in ("task_id", "catalog_revision", "preference_revision"):
        value = left.get("binding", {}).get(key)
        if value is None or value != right.get("binding", {}).get(key):
            return False
    identity = left.get("context_identity", left.get("preference_identity"))
    if not identity or identity != right.get("context_identity", right.get("preference_identity")):
        return False
    for key in ("mode", "travel_at", "provider", "provider_version", "itineraries"):
        value = left.get("route", {}).get(key)
        if not value or value != right.get("route", {}).get(key):
            return False
    return True

def validate_route_plans(answer, tools, *, identity=None):
    identity = state_identity(tools.state) if identity is None else identity
    plans = {plan.source: plan for plan in answer.route_plans}
    if len(plans) != len(answer.route_plans):
        raise ValueError("ANSWER.DUPLICATE_ROUTE_PLAN")
    required = {
        source
        for source in {r.source for r in (*answer.travel_references, *answer.itinerary_references) if r.source}
        if tools.observations.get(source, {})
        .get("route", {})
        .get("comparison", {})
        .get("option_count", 0)
    }
    def equivalent(left_id, right_id):
        return left_id == right_id or (
            left_id in answer.citations and right_id in answer.citations
            and same_reference_measurement(tools.observations.get(left_id, {}), tools.observations.get(right_id, {})))

    if any(not any(equivalent(source, planned) for planned in plans) for source in required):
        raise ValueError("ANSWER.ROUTE_PRESENTATION_PLAN_REQUIRED")
    for source_id, plan in plans.items():
        source = tools.observations.get(source_id, {})
        route = source.get("route", {})
        if source_id not in answer.citations or not (
            source.get("verified_route") or source.get("measured_reference_route")
        ):
            raise ValueError("ANSWER.ROUTE_PLAN_NOT_OBSERVED_OR_CITED")
        if source.get("context_identity", source.get("preference_identity")) != identity:
            raise ValueError("ANSWER.ROUTE_CONTEXT_CHANGED")
        if source.get("journey_input") and (
            tools.journey is None
            or source["journey_input"] != tools.journey.model_dump(mode="json")
        ):
            raise ValueError("ANSWER.ROUTE_JOURNEY_CHANGED")
        if not route.get("expires_at") or datetime.fromisoformat(
            route["expires_at"]
        ) <= datetime.now(UTC):
            raise ValueError("ANSWER.ROUTE_OBSERVATION_EXPIRED")
        comparison = compare_itineraries(route.get("itineraries", []))
        indices = plan.itinerary_indices
        valid = {o["itinerary_index"] for o in comparison["options"]}
        if (
            not valid
            or len(set(indices)) != len(indices)
            or not set(indices).issubset(valid)
        ):
            raise ValueError("ANSWER.ROUTE_SELECTION_NOT_RETURNED")
        if plan.purpose == "options":
            if len(indices) < min(2, len(valid)):
                raise ValueError("ANSWER.MULTIPLE_ROUTE_OPTIONS_REQUIRED")
        elif plan.purpose == "selected":
            if len(indices) != 1 or not plan.selection_quote or plan.selection_quote not in tools.message:
                raise ValueError("ANSWER.USER_ROUTE_SELECTION_EVIDENCE_REQUIRED")
        elif plan.purpose != "estimate" and indices != (
            comparison["rankings"][plan.purpose][0],
        ):
            raise ValueError("ANSWER.ROUTE_PRIORITY_MISMATCH")
        for index in indices:
            if not any(
                equivalent(r.source, source_id) and r.itinerary_index == index
                for r in answer.itinerary_references
            ):
                raise ValueError("ANSWER.SELECTED_ROUTE_DESCRIPTION_REQUIRED")
            if not any(
                equivalent(r.source, source_id)
                and r.kind == "verified_measurement"
                and r.metric == "total"
                and r.itinerary_index == index
                for r in answer.travel_references
            ):
                raise ValueError("ANSWER.SELECTED_ROUTE_DURATION_REQUIRED")
        if plan.purpose == "estimate":
            needed_kinds = {"route_mean", "route_median"} if len(valid) > 1 else {"verified_measurement"}
            if not any(
                equivalent(r.source, source_id) and r.kind in needed_kinds and r.metric == "total"
                for r in answer.travel_references
            ):
                raise ValueError("ANSWER.ESTIMATE_MEDIAN_OR_SINGLE_EVIDENCE_REQUIRED")


def bind_equivalent_reference_spans(answer, tools):
    """Bind duplicate text only when all copies prove ONE identical measurement.

    Never infer which different trip belongs to an ambiguous sentence, expand a
    single attribution across multiple claims, or change prose/numbers/sources.
    """
    updates = {}
    for field in ("travel_references", "itinerary_references"):
        refs = list(getattr(answer, field))
        for text in {r.text for r in refs}:
            indices = [i for i, ref in enumerate(refs) if ref.text == text]
            if len(indices) < 2 or any(refs[i].reply_start is not None or refs[i].reply_end is not None for i in indices):
                continue
            positions = []
            cursor = 0
            while (start := answer.reply.find(text, cursor)) >= 0:
                positions.append(start)
                cursor = start + len(text)
            if len(positions) != len(indices):
                continue
            first = refs[indices[0]]
            signature = first.model_dump(exclude={"source", "reply_start", "reply_end"})
            origin = tools.observations.get(first.source, {})
            if not same_reference_measurement(origin, origin):
                continue
            if any(refs[i].model_dump(exclude={"source", "reply_start", "reply_end"}) != signature
                   or not same_reference_measurement(origin, tools.observations.get(refs[i].source, {})) for i in indices):
                continue
            for i, start in zip(indices, positions, strict=True):
                refs[i] = refs[i].model_copy(update={"reply_start": start, "reply_end": start + len(text)})
        updates[field] = tuple(refs)
    return answer.model_copy(update=updates)

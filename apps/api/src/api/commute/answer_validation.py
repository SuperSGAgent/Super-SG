"""Validate numerical travel claims against exact observed evidence, not a domain."""
import re
from datetime import UTC, datetime

from api.commute.answer_contracts import exact_reply_span
from api.commute.claim_context import travel_assertion_context
from api.services.itinerary_evidence import validate_itineraries
from api.services.route_comparison_evidence import (
    measurement_values,
    validate_route_plans,
)


def validate_travel_answer(answer, tools, *, accepted_goal=None, identity,
                           source_quote_spans=()):
    validate_itineraries(answer, tools, identity=identity)
    validate_route_plans(answer, tools, identity=identity)
    # Measurement provenance, not intent classification: every numeric travel
    # clause requires its own exact current-goal or observed-route attribution.
    unit_pattern = r"(?:\d+(?:\.\d+)?|[一二两三四五六七八九十百半]+)\s*[- ]?\s*(?:分钟|分鐘|小时|小時|\b(?:minutes?|mins?|hours?|hrs?)\b)|\b(?:one|two|three|four|five|half)\s+(?:minutes?|hours?)\b"
    # Apply only to travel assertions, not ordinary arithmetic, lease deadlines
    # or cooking advice containing time units. This does not route user intent.
    clauses = list(re.finditer(r"[^，,；;。！？!?\n]+", answer.reply))
    covered_spans = []
    # The owning source-reading capability may attest exact attributed words.
    # This internal input is never model supplied; normal travel-only calls
    # have none. References claiming actual measurement still validate below.
    for start, end, text in source_quote_spans:
        if (type(start) is not int or type(end) is not int
                or not 0 <= start < end <= len(answer.reply)
                or answer.reply[start:end] != text):
            raise ValueError('ANSWER.SOURCE_QUOTATION_NOT_EXACT_SPAN')
        covered_spans.append((start, end))
    numeric_duration = r"(\d+(?:\.\d+)?)\s*[- ]?\s*(分钟|分鐘|小时|小時|\b(?:minutes?|mins?|hours?|hrs?)\b)"
    for ref in answer.travel_references:
        start, end = exact_reply_span(answer.reply, ref, error="ANSWER.TRAVEL_REFERENCE_NOT_EXACT_SPAN")
        measured = [(float(m.group(1)) * (60 if m.group(2).lower() in
                    {"小时", "小時", "hour", "hours", "hr", "hrs"} else 1))
                    for m in re.finditer(numeric_duration, ref.text, re.IGNORECASE)]
        if not measured or (ref.kind == "user_goal" and any(abs(n - ref.minutes) > 0.001 for n in measured)):
            raise ValueError("ANSWER.TRAVEL_REFERENCE_NUMBER_MISMATCH")
        if ref.kind == "user_goal":
            if ref.metric != "total" or ref.itinerary_index is not None:
                raise ValueError("ANSWER.TRAVEL_GOAL_IS_TOTAL_NOT_AN_ITINERARY")
            if accepted_goal != ref.minutes:
                raise ValueError("ANSWER.TRAVEL_GOAL_NOT_IN_ACCEPTED_STATE")
        else:
            source = tools.observations.get(ref.source or "", {})
            if source.get("journey_input") and (
                tools.journey is None or source["journey_input"] != tools.journey.model_dump(mode="json")
            ):
                raise ValueError("ANSWER.ROUTE_JOURNEY_CHANGED")
            reference_only = source.get("measured_reference_route") is True
            if not source.get("verified_route") and not reference_only:
                raise ValueError("ANSWER.UNSUPPORTED_TRAVEL_MEASUREMENT")
            if source.get("context_identity", source.get("preference_identity")) != identity:
                raise ValueError("ANSWER.ROUTE_CONTEXT_CHANGED")
            if ref.source not in answer.citations:
                raise ValueError("ANSWER.ROUTE_SOURCE_NOT_CITED")
            expires_at = source.get("route", {}).get("expires_at")
            if not expires_at or datetime.fromisoformat(expires_at) <= datetime.now(UTC):
                raise ValueError("ANSWER.ROUTE_OBSERVATION_EXPIRED")
            if reference_only and (
                source.get("measurement_scope") != "reference_endpoints_not_property_doorstep"
                or not re.search(r"参考|估算|大约|大概|约|站点间|站间|站到站|\b(?:about|roughly|approximately|reference|estimat\w*|station-to-station)\b", ref.text, re.IGNORECASE)
            ):
                raise ValueError("ANSWER.REFERENCE_ROUTE_SCOPE_REQUIRED")
            allowed = measurement_values(ref, source.get("route", {}))
            if not all(any(abs(number - actual) <= 0.001 for actual in allowed) for number in (ref.minutes, *measured)):
                raise ValueError("ANSWER.ROUTE_DURATION_MISMATCH")
        covered_spans.append((start, end))
    for clause in clauses:
        if not travel_assertion_context(clause.group()):
            continue
        for measurement in re.finditer(unit_pattern, clause.group(), re.IGNORECASE):
            start, end = clause.start() + measurement.start(), clause.start() + measurement.end()
            if not any(a <= start and end <= b for a, b in covered_spans):
                raise ValueError("ANSWER.UNSUPPORTED_TRAVEL_MEASUREMENT")
    if not set(answer.citations).issubset(tools.sources):
        raise ValueError("SOURCE_NOT_OBSERVED")

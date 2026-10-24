"""The server binds exact spans from atomic route segments without weakening facts."""

from datetime import UTC, datetime, timedelta

import pytest

from api.commute.comparison import compare_itineraries
from api.domain.capability_conversation import JourneyWireAnswer
from api.modules.journey import JourneyAdapter


def adapter():
    value = JourneyAdapter(state={}, message="怎样坐车", history=[])
    items = [{"total_seconds": seconds, "walking_seconds": 60, "transfers": 0,
              "legs": [{"mode": "subway", "from_name": "A", "to_name": "B",
                        "route_name": line, "duration_seconds": seconds}]} for seconds, line in [(600, "EW"), (1200, "DT")]]
    value.record("source-1", {"status": "succeeded", "measured_reference_route": True,
        "measurement_scope": "reference_endpoints_not_property_doorstep",
        "route": {"itineraries": items, "comparison": compare_itineraries(items),
                  "expires_at": (datetime.now(UTC) + timedelta(minutes=10)).isoformat()}})
    return value


def test_server_attaches_time_source_and_exact_spans_from_two_options():
    wire = JourneyWireAnswer(outcome="route_result", segments=[
        {"kind": "option", "text": "① 搭东西线，大概10分钟。", "source": "source-1", "itinerary_index": 0},
        {"kind": "option", "text": "② 搭滨海市区线，大概20分钟。", "source": "source-1", "itinerary_index": 1}],
        presentations=[{"source": "source-1", "purpose": "options"}])
    answer = adapter().validate_final(wire)
    assert answer.reply == wire.reply
    assert answer.citations == ("source-1",)
    assert [r.minutes for r in answer.travel_references] == [10, 20]
    assert [r.text for r in answer.itinerary_references] == [s.text for s in wire.segments]
    bad = wire.model_copy(update={"segments": (wire.segments[0].model_copy(update={"text": "① 搭南北线，大概10分钟。"}), wire.segments[1])})
    with pytest.raises(ValueError, match="LINE_NOT_RETURNED"):
        adapter().validate_final(bad)


def test_mean_is_computed_from_provider_not_model_metadata():
    wire = JourneyWireAnswer(outcome="route_result", segments=[{"kind": "summary", "text": "车程大概15分钟。", "source": "source-1"}],
                             presentations=[{"source": "source-1", "purpose": "estimate"}])
    answer = adapter().validate_final(wire)
    assert answer.travel_references[0].minutes == 15 and answer.travel_references[0].kind == "route_mean"
    bad = wire.model_copy(update={"segments": (wire.segments[0].model_copy(update={"text": "车程大概5分钟。"}),)})
    with pytest.raises(ValueError, match="DURATION_MISMATCH"):
        adapter().validate_final(bad)


def test_plain_prose_cannot_smuggle_unobserved_minutes():
    with pytest.raises(ValueError, match="UNSUPPORTED_TRAVEL_MEASUREMENT"):
        adapter().validate_final(JourneyWireAnswer(outcome="advice", segments=[{"kind": "text", "text": "车程大概10分钟。"}]))


def test_unavailable_requires_a_real_owned_tool_attempt_not_a_model_guess():
    value = adapter()
    wire = JourneyWireAnswer(outcome="unavailable", segments=[{"kind": "text", "text": "无法重算。"}])
    with pytest.raises(ValueError, match="ACTUAL_TOOL_ATTEMPT"):
        value.validate_final(wire)
    value.record_failure("source-2", {"status": "failed", "code": "ROUTE.TIMEOUT"})
    assert value.validate_final(wire).reply == "无法重算。"

"""One station measurement can support two listing ledgers, not two homes' geo."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
from test_journey_segments import adapter

from api.commute.answer_contracts import RoutePlan, TravelReference
from api.commute.answer_validation import validate_travel_answer
from api.domain.capability_conversation import JourneyAnswer
from api.services.route_comparison_evidence import same_reference_measurement


def shared():
    value = adapter()
    first = value.observations["source-1"]
    first.update(origin_reference={"address": "SAME ACTUAL STATION"},
                 destination_reference={"address": "SAME ACTUAL CAMPUS"},
                 binding={"task_id": "owned-task", "catalog_revision": "catalog1", "preference_revision": 0, "listing_id": "homeA"})
    first["route"].update(mode="transit", travel_at="2026-10-26T08:30:00+08:00", provider="onemap", provider_version="routing-v2")
    second = deepcopy(first)
    second["binding"]["listing_id"] = "homeB"
    second["route"]["expires_at"] = (datetime.now(UTC) + timedelta(minutes=9)).isoformat()
    value.sources["source-2"] = {"tool": "commute.check"}
    value.observations["source-2"] = second
    answer = JourneyAnswer(reply="站点间车程大概15分钟。", citations=["source-1", "source-2"],
        travel_references=[TravelReference(text="大概15分钟", kind="route_mean", minutes=15, source="source-1")],
        route_plans=[RoutePlan(source="source-1", purpose="estimate"), RoutePlan(source="source-2", purpose="estimate")])
    return value, answer


def test_identical_current_reference_query_shares_one_numeric_span_without_deleting_ledgers():
    value, answer = shared()
    assert same_reference_measurement(value.observations["source-1"], value.observations["source-2"])
    validate_travel_answer(answer, value, identity=value.identity)
    validate_travel_answer(answer.model_copy(update={"route_plans": answer.route_plans[:1]}), value, identity=value.identity)
    assert value.observations["source-1"]["binding"]["listing_id"] == "homeA"
    assert value.observations["source-2"]["binding"]["listing_id"] == "homeB"


@pytest.mark.parametrize("changed", ["origin", "destination", "time", "task", "context", "provider", "expired", "itinerary", "doorstep"])
def test_lookalike_or_stale_measurements_do_not_share_proof(changed):
    value, answer = shared()
    second = value.observations["source-2"]
    if changed in {"origin", "destination"}:
        second[changed + "_reference"]["address"] = "DIFFERENT ADDRESS"
    elif changed == "time":
        second["route"]["travel_at"] = "2026-10-26T18:00:00+08:00"
    elif changed == "task":
        second["binding"]["task_id"] = "another-owned-task"
    elif changed == "context":
        second["context_identity"] = "other-needs"
    elif changed == "provider":
        second["route"]["provider_version"] = "different-version"
    elif changed == "expired":
        second["route"]["expires_at"] = "2020-01-01T00:00:00+00:00"
    elif changed == "itinerary":
        second["route"]["itineraries"][0]["total_seconds"] = 1000
    else:
        second["verified_route"] = True
    assert not same_reference_measurement(value.observations["source-1"], second)
    with pytest.raises(ValueError):
        validate_travel_answer(answer, value, identity=value.identity)

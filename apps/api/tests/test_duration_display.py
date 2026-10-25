import pytest
from test_route_comparison import route, source

from api.commute.display import (
    admissible_duration_values,
    display_minutes,
    duration_display_hints,
)
from api.domain.conversation_agent import AgentStep, TravelReference
from api.services.conversation_agent import validate_answer


def test_exact_half_minute_rounds_naturally_without_accepting_wrong_minutes():
    assert display_minutes(24.5) == 25
    assert 25 in admissible_duration_values(24.5)
    assert 26 not in admissible_duration_values(24.5)
    observed = source([route(1470, 30, 0, "DT")])
    valid = AgentStep(action="answer", reply="公共交通大概25分钟", citations=["source-1"],
        route_plans=[{"source": "source-1", "purpose": "estimate", "itinerary_indices": [0]}],
        itinerary_references=[{"text": "公共交通大概25分钟", "source": "source-1", "itinerary_index": 0}],
        travel_references=[TravelReference(kind="verified_measurement", text="公共交通大概25分钟",
            source="source-1", minutes=25, itinerary_index=0)])
    validate_answer(valid, observed)
    with pytest.raises(ValueError, match="DURATION_MISMATCH"):
        validate_answer(valid.model_copy(update={"reply": "公共交通大概26分钟", "itinerary_references": (
            valid.itinerary_references[0].model_copy(update={"text": "公共交通大概26分钟"}),), "travel_references": (
            valid.travel_references[0].model_copy(update={"text": "公共交通大概26分钟", "minutes": 26}),)}), observed)


def test_display_hints_keep_option_indices_and_do_not_invent_missing_walks():
    hints = duration_display_hints({"comparison": {"mean_minutes": 24.5},
        "itineraries": [{"total_seconds": 1470}, {"total_seconds": 1800, "walking_seconds": 90}]})
    assert hints["mean_minutes"] == 25
    assert hints["itineraries"] == [{"index": 0, "total_minutes": 25},
        {"index": 1, "total_minutes": 30, "walking_minutes": 2}]
    for invalid in (float("nan"), float("inf"), -1):
        with pytest.raises(ValueError, match="INVALID_MEASUREMENT"):
            display_minutes(invalid)

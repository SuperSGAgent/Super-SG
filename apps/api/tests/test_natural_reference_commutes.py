"""Natural wording must retain the exact source and reversible assumptions."""
from types import SimpleNamespace

import pytest
from test_route_comparison import route, source

from api.commute.comparison import compare_itineraries
from api.domain.campus_references import SMU_QUERY, campus_query, default_campus
from api.domain.conversation_agent import AgentStep, TravelReference
from api.domain.location_catalog import station_reference
from api.domain.reference_points import origin_reference_points
from api.services.conversation_agent import validate_answer
from api.services.location_references import DestinationReferenceLookup
from api.services.route_comparison_evidence import measurement_values


def test_title_station_span_is_used_but_marketing_schools_are_not_origins():
    title = "花拉公园地铁站普通房，近NAFA Lasalle SMU Kaplan"
    points = origin_reference_points(None, {}, title=title)
    assert len(points) == 1
    assert points[0].query == "花拉公园地铁站"
    assert points[0].source_field == "title"
    assert points[0].label == "Farrer Park MRT"
    assert not origin_reference_points(None, {}, title="近NAFA Lasalle SMU Kaplan")
    assert not origin_reference_points(None, {}, description="不靠近花拉公园地铁站")


def test_description_station_and_precise_address_priority():
    points = origin_reference_points(None, {"source_details":{"address":"10 Jurong East Street 12"}}, description="Near Farrer Park MRT, close to SMU")
    assert points[0].basis == "advertised_address"
    assert points[-1].query == "Farrer Park MRT"
    assert points[-1].source_field == "description"
    assert len(origin_reference_points(None, {}, title="Farrer Park MRT", description="花拉公园地铁站")) == 1
    assert not origin_reference_points(None, {}, description="I work at SMU and prefer Farrer Park")


def test_smu_institution_default_does_not_override_specific_building():
    assert default_campus("SMU") and campus_query("新加坡管理大学") == SMU_QUERY
    for query in ("SMU School of Accountancy", "SMU 60 Stamford Road", "81 Victoria Street Singapore 188065"):
        assert not default_campus(query)
    calls=[]
    def resolve(query):
        calls.append(query)
        return SimpleNamespace(model_copy=lambda update: update)
    DestinationReferenceLookup(SimpleNamespace(resolve=resolve)).resolve("SMU")
    assert calls == [SMU_QUERY]


def mean_answer(minutes=30, text="坐公共交通大概30分钟"):
    return AgentStep(action="answer", reply=text, citations=["source-1"],
        route_plans=[{"source":"source-1", "purpose":"estimate"}],
        travel_references=[{"text":text,"kind":"route_mean","minutes":minutes,"source":"source-1"}])


def test_mean_is_recomputed_from_distinct_plans_not_first_or_median():
    items=[route(600,60,0,"A"),route(1200,60,0,"B"),route(3600,60,0,"C")]
    comparison=compare_itineraries(items)
    assert comparison["mean_minutes"] == 30 and comparison["median_minutes"] == 20
    assert compare_itineraries(items + [items[0]])["mean_minutes"] == 30
    t=source(items)
    t.observations["source-1"].update(measured_reference_route=True, measurement_scope="reference_endpoints_not_property_doorstep")
    validate_answer(mean_answer(),t)
    with pytest.raises(ValueError, match="DURATION_MISMATCH"):
        validate_answer(mean_answer(20,"公共交通大概20分钟"),t)
    with pytest.raises(ValueError, match="MULTIPLE_OPTIONS"):
        measurement_values(mean_answer().travel_references[0],source(items[:1]).observations["source-1"]["route"])
    with pytest.raises(ValueError, match="NOT_AN_ITINERARY"):
        measurement_values(TravelReference(kind="route_mean",minutes=30,text="大概30分钟",itinerary_index=0),t.observations["source-1"]["route"])


def test_chinese_station_without_mrt_prefix_does_not_require_alias_confirmation():
    for value in ("花拉公园站", "花拉公園地鐵站", "Farrer Park MRT"):
        assert station_reference(value).query == "FARRER PARK MRT STATION"


def test_named_faculty_is_explicit_identity_not_administration_default():
    assert not default_campus("SMU会计学院")
    assert campus_query("SMU会计学院") == "SINGAPORE MANAGEMENT UNIVERSITY (SCHOOL OF ACCOUNTANCY)"
    assert campus_query("SMU 60 Stamford Road 178900") is None
    assert campus_query("unknown campus") is None

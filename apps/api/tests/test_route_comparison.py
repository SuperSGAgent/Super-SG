from types import SimpleNamespace

import pytest
from test_conversation_commutes import observed

from api.commute.comparison import (
    attach_comparison,
    cache_itineraries,
    compare_itineraries,
)
from api.domain.conversation_agent import AgentStep, TravelReference
from api.services.conversation_agent import validate_answer
from api.services.route_comparison_evidence import (
    measurement_values,
    validate_route_plans,
)


def route(seconds, walks, changes, line):
    return {
        "total_seconds": seconds,
        "walking_seconds": walks,
        "transfers": changes,
        "total_distance_meters": 10000,
        "legs": [
            {"route_name": line, "mode": "subway", "from_name": "A", "to_name": "B"}
        ],
    }


ITEMS = [
    route(2400, 600, 2, "TE"),
    route(3000, 300, 0, "NS"),
    route(3600, 120, 1, "EW"),
]


def source(items=ITEMS):
    t = observed()
    t.observations["source-1"]["route"] = attach_comparison(
        {
            "itineraries": items,
            "total_minutes": items[0]["total_seconds"] / 60 if items else None,
            "expires_at": "2099-01-01T00:00:00+00:00",
        }
    )
    return t


def estimate(minutes=50, text="本次3个可用方案的通勤参考中位数约50分钟"):
    return AgentStep(
        action="answer",
        reply=text,
        citations=["source-1"],
        route_plans=[{"source": "source-1", "purpose": "estimate"}],
        travel_references=[
            {
                "text": text,
                "kind": "route_median",
                "minutes": minutes,
                "source": "source-1",
            }
        ],
    )


def choice(indices=(0, 1), purpose="options"):
    spans = [
        f"方案{i + 1}：搭{ITEMS[i]['legs'][0]['route_name']}线，参考全程约{ITEMS[i]['total_seconds'] // 60}分钟"
        for i in indices
    ]
    return AgentStep(
        action="answer",
        reply="；".join(spans),
        citations=["source-1"],
        route_plans=[
            {"source": "source-1", "purpose": purpose, "itinerary_indices": indices}
        ],
        itinerary_references=[
            {"text": span, "source": "source-1", "itinerary_index": i}
            for i, span in zip(indices, spans, strict=True)
        ],
        travel_references=[
            {
                "text": span,
                "kind": "verified_measurement",
                "minutes": ITEMS[i]["total_seconds"] / 60,
                "source": "source-1",
                "itinerary_index": i,
            }
            for i, span in zip(indices, spans, strict=True)
        ],
    )


def test_statistics_use_actual_seconds_even_count_and_do_not_change_input():
    assert compare_itineraries(ITEMS)["median_minutes"] == 50
    assert compare_itineraries([ITEMS[0], ITEMS[2]])["median_minutes"] == 50
    assert compare_itineraries([ITEMS[0]])["median_minutes"] == 40
    assert compare_itineraries([])["median_minutes"] is None
    assert compare_itineraries([ITEMS[0], ITEMS[0], ITEMS[2]])["option_count"] == 2
    assert compare_itineraries(ITEMS)["rankings"] == {
        "fastest": [0, 1, 2],
        "fewest_transfers": [1, 2, 0],
        "least_walking": [2, 1, 0],
    }
    assert ITEMS[0]["total_seconds"] == 2400


def test_median_requires_separate_grounded_label_and_cannot_be_an_itinerary_time():
    validate_answer(estimate(), source())
    for invalid in [
        estimate(40, "通勤参考中位数约40分钟"),
        estimate(50, "通勤参考约50分钟"),
    ]:
        with pytest.raises(ValueError):
            validate_answer(invalid, source())
    with pytest.raises(ValueError, match="MULTIPLE_OPTIONS"):
        measurement_values(
            estimate(40, "通勤参考中位数约40分钟").travel_references[0],
            source([ITEMS[0]]).observations["source-1"]["route"],
        )
    with pytest.raises(ValueError, match="NOT_AN_ITINERARY"):
        measurement_values(
            TravelReference(
                text="参考中位数50分钟",
                kind="route_median",
                minutes=50,
                itinerary_index=0,
            ),
            source().observations["source-1"]["route"],
        )


@pytest.mark.parametrize(
    "purpose,index", [("fastest", 0), ("fewest_transfers", 1), ("least_walking", 2)]
)
def test_explicit_priority_uses_correct_ranking_not_fastest_every_time(purpose, index):
    validate_answer(choice((index,), purpose), source())
    with pytest.raises(ValueError, match="PRIORITY_MISMATCH"):
        validate_answer(choice(((index + 1) % 3,), purpose), source())


def test_route_question_requires_multiple_actual_choices_and_distinct_indexes():
    validate_answer(choice(), source())
    with pytest.raises(ValueError, match="MULTIPLE_ROUTE_OPTIONS"):
        validate_answer(choice((0,)), source())
    with pytest.raises(ValueError, match="SELECTION_NOT_RETURNED"):
        validate_route_plans(choice((0, 0)), source())
    validate_answer(choice((0,)), source([ITEMS[0]]))


def test_each_total_and_walk_measurement_binds_to_its_actual_itinerary():
    route_payload = source().observations["source-1"]["route"]
    ref = TravelReference(
        text="参考步行约5分钟",
        kind="verified_measurement",
        metric="walking",
        itinerary_index=1,
        minutes=5,
    )
    assert 5 in measurement_values(ref, route_payload)
    assert 50 in measurement_values(
        ref.model_copy(update={"metric": "total"}), route_payload
    )
    assert 50 not in measurement_values(ref, route_payload)
    with pytest.raises(ValueError, match="INDEX_REQUIRED"):
        measurement_values(
            ref.model_copy(update={"itinerary_index": None}), route_payload
        )
    with pytest.raises(ValueError, match="NOT_RETURNED"):
        measurement_values(
            ref.model_copy(update={"itinerary_index": 2}), {"itineraries": [ITEMS[0]]}
        )


def test_median_retains_current_state_source_and_expiry_guards():
    t = source()
    t.observations["source-1"]["route"]["expires_at"] = "2020-01-01T00:00:00+00:00"
    with pytest.raises(ValueError, match="EXPIRED"):
        validate_answer(estimate(), t)
    t = source()
    t.observations["source-1"]["preference_identity"] = "other"
    with pytest.raises(ValueError, match="CONTEXT_CHANGED"):
        validate_answer(estimate(), t)
    with pytest.raises(ValueError, match="CITED"):
        validate_answer(estimate().model_copy(update={"citations": ()}), source())


def test_old_cache_is_one_observation_not_fake_alternatives():
    old = SimpleNamespace(status="available", total_seconds=2400, evidence={}, legs=[])
    assert compare_itineraries(cache_itineraries(old))["option_count"] == 1
    old.evidence = {"itineraries": ITEMS}
    assert compare_itineraries(cache_itineraries(old))["median_minutes"] == 50


def test_skewed_durations_are_median_not_arithmetic_mean():
    items = [route(n, 300, 1, "NS") for n in (1200, 2400, 5400)]
    assert compare_itineraries(items)["median_minutes"] == 40
    assert compare_itineraries(items)["median_minutes"] != 50


def test_even_median_may_not_be_an_actual_itinerary_and_stored_summary_cannot_override_it():
    t = source([ITEMS[0], ITEMS[2]])
    payload = t.observations["source-1"]["route"]
    payload["comparison"]["median_minutes"] = 999
    ref = TravelReference(text="本次2方案参考中位数约50分钟", kind="route_median", minutes=50)
    assert 50 in measurement_values(ref, payload)
    assert 50 not in measurement_values(ref.model_copy(update={"kind":"verified_measurement", "itinerary_index":0}), payload)


def test_user_may_choose_a_slower_actual_route_without_forcing_rank_winner():
    t=source();t.message="我选第三条，经过Woodlands那条"
    a=choice((2,),"selected")
    plan=a.route_plans[0].model_copy(update={"selection_quote":"我选第三条"})
    a=a.model_copy(update={"route_plans":(plan,)})
    validate_answer(a,t)
    with pytest.raises(ValueError,match="SELECTION_EVIDENCE_REQUIRED"):
        validate_answer(a.model_copy(update={"route_plans":(plan.model_copy(update={"selection_quote":"编造的确认"}),)}),t)


def test_user_goal_cannot_be_relabelled_as_walking_or_an_actual_itinerary():
    t=source()
    for extra in ({"metric":"walking"},{"itinerary_index":0}):
        a=AgentStep(action="answer",reply="通勤目标30分钟",travel_references=[
            {"text":"通勤目标30分钟","kind":"user_goal","minutes":30,**extra}])
        with pytest.raises(ValueError,match="GOAL_IS_TOTAL_NOT_AN_ITINERARY"):
            validate_answer(a,t)


def test_provider_exact_metadata_and_rounded_prose_bind_to_the_same_observation():
    items = [route(1800, 300, 0, "A"), route(1822, 300, 1, "B"), route(1900, 300, 2, "C")]
    t = source(items)
    valid = estimate(1822 / 60, "本次3个方案的通勤参考中位数约30分钟")
    validate_answer(valid, t)
    # Wrong display OR wrong metadata still fails; this is rounding, not a
    # tolerance that could accept another candidate or another query's time.
    with pytest.raises(ValueError):
        validate_answer(estimate(1822 / 60, "通勤参考中位数约31分钟"), t)
    with pytest.raises(ValueError):
        validate_answer(estimate(31, "通勤参考中位数约30分钟"), t)


def test_cited_route_artifact_without_travel_claim_needs_no_presentation_plan():
    # A selected listing can inherit a route provenance citation even when prose
    # only discusses its advertising restrictions, not route measurements.
    answer = AgentStep(action="answer", reply="这条广告仍需核实入住限制。", citations=["source-1"])
    validate_answer(answer, source())
    measured = estimate().model_copy(update={"route_plans": ()})
    with pytest.raises(ValueError, match="PRESENTATION_PLAN_REQUIRED"):
        validate_answer(measured, source())


def test_server_binds_only_unambiguous_aggregate_presentation_not_wrong_numbers():
    from api.services.conversation_agent import bind_execution_evidence
    t = source()
    t.sources = {"source-1"}
    t.source_listing_ids = {}
    for minutes in (50, 999):
        raw = estimate(minutes).model_copy(update={"route_plans": ()})
        bound = bind_execution_evidence(raw, t)
        assert bound.route_plans[0].purpose == "estimate"
        if minutes == 50:
            validate_answer(bound, t)
        else:
            with pytest.raises(ValueError):
                validate_answer(bound, t)

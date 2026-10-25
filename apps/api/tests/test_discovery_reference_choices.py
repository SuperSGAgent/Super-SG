from types import SimpleNamespace
from uuid import uuid4

from api.domain.candidate_discovery import discovery_index
from api.domain.reference_points import origin_reference_points
from api.services.conversation_tool_view import model_tool_view


def test_discovery_is_bounded_pageable_metadata_not_verified_match():
    rows = [SimpleNamespace(listing_id=uuid4(), observation_id=uuid4(),
        title="Room", address="Area", monthly_rent_sgd=None,
        advisor_evidence=None, hard_failure_reasons=()) for _ in range(131)]
    first = discovery_index(rows)
    second = discovery_index(rows, offset=first["candidate_index_next_offset"])
    ids = [r["listing_id"] for page in (first, second) for r in page["candidate_index"]]
    assert len(first["candidate_index"]) == 96
    assert len(ids) == len(set(ids)) == 131
    assert second["candidate_index_next_offset"] is None
    assert not first["discovery_coverage"]["index_complete"]
    assert not first["discovery_coverage"]["detailed_or_routed_all"]
    assert not second["discovery_coverage"]["index_complete"]  # earlier page separate


def test_source_station_lists_share_suffix_but_ride_destinations_are_not_origins():
    text = ("8 mins to BENDEMEER MRT\n"
            "10 mins to FARRER PARK, LAVENDER & BOON KENG MRT\n"
            "6 MRT stops to Harbourfront MRT")
    points = origin_reference_points("Farrer Park", {}, description=text)
    labels = [p.label for p in points]
    assert labels[0] == "Bendemeer MRT"
    assert {"Farrer Park MRT", "Lavender MRT", "Boon Keng MRT"} <= set(labels)
    assert "Harbourfront MRT" not in labels
    assert points[0].advertised_access_minutes == 8
    assert points[0].source_quote and points[0].source_quote in text


def test_compact_view_keeps_alternative_coverage_not_full_duplicate_graphs():
    raw = {"route": {}, "other_origin_references_not_compared": ["Lavender MRT"],
        "origin_comparison": {"measured_reference_count": 2},
        "origin_measurements": [{"result": "full provider proof"}]}
    view = model_tool_view(raw)
    assert view["other_origin_references_not_compared"] == ["Lavender MRT"]
    assert view["origin_comparison"] == raw["origin_comparison"]
    assert "origin_measurements" not in view and "origin_measurements" in raw


def test_explicit_station_outside_catalog_retains_source_without_second_alias_lookup():
    from api.domain.reference_points import origin_reference_points
    points = origin_reference_points(None, {}, description="近站点 (Future Garden MRT)，步行前往。")
    assert any(p.query == "Future Garden MRT" and p.label == "Future Garden MRT" for p in points)
    assert all(p.basis == "advertised_station" for p in points)

from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session
from test_rental_constraint_fidelity_postgres import engine, inventory

from api.domain.campus_references import default_campus
from api.domain.conversation_agent import (
    CompareCommutes,
    ConversationContext,
    SearchHomes,
)
from api.domain.preferences import PreferenceState
from api.services.commute_comparison import MemoProvider, compare_candidates
from api.services.conversation_tools import ConversationTools

__all__ = ["engine", "inventory"]


def test_default_campus_is_exact_and_reversible():
    assert default_campus("NUS") and default_campus("NUS Kent ridge")
    assert not default_campus("NUS Bukit Timah")
    assert not default_campus("NUS UTown")
    assert not default_campus("NUS 15 Kent Ridge Drive")


def test_catalog_default_query_keeps_original_user_text():
    from api.services.location_references import DestinationReferenceLookup
    provider = SimpleNamespace(resolve=lambda q: SimpleNamespace(model_copy=lambda update: (q, update)))
    assert DestinationReferenceLookup(provider).resolve("NUS") == ("NATIONAL UNIVERSITY OF SINGAPORE (UNIVERSITY HALL)", {"query_text": "NUS"})


def test_full_search_pagination_and_model_continuation(inventory, monkeypatch):
    t = ConversationTools(ConversationContext(preferences=PreferenceState()),
                          message="先比较所有候选", message_id="all-pages")
    # Explicit selection bypasses private-room provisional default in this whole-unit fixture.
    with Session(inventory) as session:
        first = t.execute(SearchHomes(tool="listings.search"), session=session, explicit_selection=True)
        assert first["total"] == 60
        assert first["locality_coverage"]["retrieved_pages"] == 2
        assert len(t.search_result.listings) == 60
        assert len(first["listings"]) == 12 and first["next_offset"] == 12
        seen = {r["listing_id"] for r in first["listings"]}
        for offset in (12, 24, 36, 48):
            page = t.execute(SearchHomes(tool="listings.search", offset=offset), session=session, explicit_selection=True)
            seen.update(r["listing_id"] for r in page["listings"])
        assert len(seen) == 60 and len(t.observed_listing_ids) == 60
        assert page["next_offset"] is None
        # A late relevant lead must survive the second ranking, not be buried by timestamp.
        from api.domain.advisor_ranking import rank_search_result
        from api.domain.search import SearchReason
        last = t.search_result.listings[-1]
        local = last.model_copy(update={"match_reasons": (*last.match_reasons,
            SearchReason(code="DESTINATION_COARSE_HINT", field="address", explanation="source area hint, not a route"))})
        full = t.search_result.model_copy(update={"listings": (*t.search_result.listings[:-1], local)})
        assert rank_search_result(t.state, full).listings[0].listing_id == last.listing_id


def rows(n):
    return [SimpleNamespace(listing_id=uuid4(), observation_id=uuid4()) for _ in range(n)]


def test_failed_first_candidate_does_not_hide_remaining_and_partial_is_explicit():
    candidates = rows(9)
    def check(row):
        return {"status": "needs_reference" if row is candidates[0] else "succeeded",
                "measured_reference_route": row is not candidates[0],
                "route": {"comparison": {"median_minutes": 29}},
                "listing": {"listing_id": str(row.listing_id)}}
    result = compare_candidates(candidates, check)
    assert len(result["route_observations"]) == 4
    assert len(result["coverage"]["measured_ids"]) == 3
    assert result["coverage"]["unexamined_after_batch"] == 5
    assert result["next_offset"] == 4 and not result["coverage"]["complete"]
    other = compare_candidates(candidates, check, offset=8)
    assert other["next_offset"] is None
    assert other["coverage"]["earlier_batches_not_recounted"] == 8
    assert not other["coverage"]["complete"]


def test_batch_budget_stops_before_another_bounded_call():
    times = iter([0, 0, 19])
    result = compare_candidates(rows(4), lambda r: {"listing": {"listing_id": str(r.listing_id)}}, clock=lambda: next(times))
    assert len(result["route_observations"]) == 1
    assert result["next_offset"] == 1


def test_invalid_batch_parameters_rejected():
    with pytest.raises(ValueError):
        CompareCommutes(tool="commute.compare", limit=99)


def test_memo_keeps_scenarios_separate_and_failure_not_cached():
    from api.domain.journeys import JourneyState
    calls = []
    p = MemoProvider(SimpleNamespace(calculate=lambda q: calls.append(q) or {"n": len(calls)}), "calculate")
    one = JourneyState()
    assert p.calculate(one) == p.calculate(one)
    p.calculate(one.model_copy(update={"mode": "walk"}))
    assert len(calls) == 2


def test_batch_first_call_refreshes_owned_search_without_duplicate_auto_routes(inventory, monkeypatch):
    from api.services import conversation_commutes
    from api.services.conversation_tools import ConversationTools
    t = ConversationTools(ConversationContext(preferences=PreferenceState()),
                          message="继续比较", message_id="continue")
    # Synthetic fixture deliberately uses whole units, not a private-room assumption.
    original = t.execute
    def execute(call, **kw):
        if isinstance(call, SearchHomes):
            assert kw.get("background_routes") is False
            kw["explicit_selection"] = True
        return original(call, **kw)
    monkeypatch.setattr(t, "execute", execute)
    monkeypatch.setattr(conversation_commutes, "check_candidate_commute", lambda *a, **k: {"status": "needs_destination"})
    with Session(inventory) as session:
        result = t.execute(CompareCommutes(tool="commute.compare", offset=4), session=session)
        assert result["refreshed_search"]["comparison_candidates"] == 60
        assert len(result["coverage"]["attempted_ids"]) == 4
        assert result["next_offset"] == 8


def test_model_and_commute_pagination_are_different_contracts(inventory, monkeypatch):
    t = ConversationTools(ConversationContext(preferences=PreferenceState()),
                          message="NUS", message_id="different-offsets", allow_commute=True)
    from api.domain.search import ListingSearchRequest
    monkeypatch.setattr("api.services.conversation_tools.search_request_for_preferences",
                        lambda *a, **kw: ListingSearchRequest(destination_anchors=("NUS",), advisor_policy=True))
    original = t.execute
    def execute(call, **kw):
        if isinstance(call, CompareCommutes):
            return {"status": "succeeded", "next_offset": 4, "route_observations": []}
        return original(call, **kw)
    monkeypatch.setattr(t, "execute", execute)
    with Session(inventory) as session:
        result = t.execute(SearchHomes(tool="listings.search"), session=session, explicit_selection=True)
        assert result["next_offset"] == 12
        assert result["commute_next_offset"] == 4


def test_compact_view_preserves_numeric_indices_and_full_persisted_evidence():
    from copy import deepcopy

    from api.services.conversation_tool_view import model_tool_view
    raw = {"listings": [{"listing_id": "one", "title": "source", "source_excerpt": "x" * 1200}],
           "route_observations": [{"source_id": "source-1-route-1", "listing": {"listing_id": "one"},
               "measured_reference_route": True, "measurement_scope": "reference_endpoints_not_property_doorstep",
               "route": {"comparison": {"median_minutes": 28}, "itineraries": [{"total_seconds": 1680,
                   "legs": [{"sequence": 1, "route_name": "95", "from_name": "A", "to_name": "B", "start_time": "raw-time"}]}]}}]}
    saved = deepcopy(raw)
    view = model_tool_view(raw)
    assert raw == saved
    child = view["route_observations"][0]
    assert child["source_id"] == "source-1-route-1"
    assert child["route"]["comparison"]["median_minutes"] == 28
    assert child["route"]["itineraries"][0]["total_seconds"] == 1680
    assert child["route"]["itineraries"][0]["legs"][0]["route_name"] == "95"
    assert len(view["listings"][0]["source_excerpt"]) == 650

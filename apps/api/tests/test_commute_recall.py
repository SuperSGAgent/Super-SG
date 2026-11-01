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
        assert first["locality_coverage"]["retrieved_pages"] == 1  # One full-pool compilation, all60 retained.
        assert len(t.search_result.listings) == 60
        assert len(first["listings"]) == 12 and first["next_offset"] == 12
        assert len(first["candidate_index"]) == 60
        assert first["discovery_coverage"]["index_complete"]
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
        assert result["commute_next_offset"] == 0
        assert "route_observations" not in result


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


def test_explicit_selection_routes_only_observed_ids_not_arbitrary_first_four(inventory, monkeypatch):
    from api.services import conversation_commutes
    t = ConversationTools(ConversationContext(preferences=PreferenceState()), message="比较这两套", message_id="selected", allow_commute=True)
    attempted = []
    def check(*a, **kw):
        attempted.append(kw["listing_id"])
        return {"status": "needs_reference"}
    monkeypatch.setattr(conversation_commutes, "check_candidate_commute", check)
    with Session(inventory) as session:
        t.execute(SearchHomes(tool="listings.search"), session=session, explicit_selection=True)
        selected = tuple(t.search_result.listings[i].listing_id for i in (8, 10))
        result = t.execute(CompareCommutes(tool="commute.compare", listing_ids=selected), session=session)
        assert attempted == list(selected)
        assert result["coverage"]["attempted_ids"] == [str(i) for i in selected]
        assert result["selection_scope"] == "explicit_observed_ids"
        assert result["coverage"]["candidate_total"] == 2
        assert result["coverage"]["complete"]
        # Metadata discovery now exposes IDs beyond the12 detailed cards. This
        # does not authorize an arbitrary ID outside the observed current index.
        later = t.search_result.listings[25].listing_id
        t.execute(CompareCommutes(tool="commute.compare", listing_ids=(later,)), session=session)
        with pytest.raises(ValueError, match="NOT_SHOWN"):
            t.execute(CompareCommutes(tool="commute.compare", listing_ids=(uuid4(),)), session=session)
        assert attempted == [*selected, later]
    with pytest.raises(ValueError):
        CompareCommutes(tool="commute.compare", listing_ids=selected, offset=1)


def test_final_selection_ledger_is_per_id_and_current_identity_only():
    from api.domain.conversation_agent import AgentStep
    from api.domain.preference_identity import state_identity
    from api.domain.search import ListingSearchRequest
    from api.services.selection_commutes import (
        selected_commute_coverage,
    )
    t = ConversationTools(ConversationContext(preferences=PreferenceState()), message="比较这些", message_id="ledger", allow_commute=True)
    t.search_request = ListingSearchRequest(destination_anchors=("NUS",))
    selected = tuple(uuid4() for _ in range(3))
    answer = AgentStep(action="answer", reply="以下是广告线索。", listing_ids=selected)
    t.observations = {
        "source-1": {"tool": "commute.check", "listing": {"listing_id": str(selected[0])}, "measured_reference_route": True, "preference_identity": state_identity(t.state)},
        "source-2": {"tool": "commute.check", "listing": {"listing_id": str(selected[1])}, "status": "unavailable", "reason": "timeout", "preference_identity": state_identity(t.state)},
        "source-3": {"tool": "commute.check", "listing": {"listing_id": str(selected[2])}, "verified_route": True, "preference_identity": "old-context"},
    }
    assert list(selected_commute_coverage(answer, t).values()) == ["measured_reference_route", "unavailable:timeout", "unchecked"]
    assert answer.reply == "以下是广告线索。"  # Ledger evidence does not rewrite user prose.


def test_model_comparison_parameters_pass_the_real_workflow_registry_contract():
    from api.domain.workflows import TOOL_REGISTRY
    t = ConversationTools(ConversationContext(preferences=PreferenceState()), message="比较", message_id="registry")
    selected = tuple(uuid4() for _ in range(2))
    call = CompareCommutes(tool="commute.compare", listing_ids=selected)
    approved = TOOL_REGISTRY[call.tool].parameters_model.model_validate(t.parameters(call))
    assert approved.listing_ids == selected
    with pytest.raises(ValueError):
        TOOL_REGISTRY[call.tool].parameters_model.model_validate(t.parameters(call) | {"arbitrary": True})


def test_closure_retains_current_selection_and_prepares_observed_comparison_pool(inventory):
    from api.domain.conversation_agent import AgentStep
    from api.domain.preference_identity import state_identity
    from api.domain.search import ListingSearchRequest
    from api.services.selection_commutes import selected_comparison_call
    t = ConversationTools(ConversationContext(preferences=PreferenceState()), message="比较通勤", message_id="closure", allow_commute=True)
    with Session(inventory) as session:
        t.execute(SearchHomes(tool="listings.search"), session=session, explicit_selection=True)
    t.search_request = ListingSearchRequest(destination_anchors=("NUS",))
    from api.services.search_locality import SearchLocality
    t.search_locality = SearchLocality('NUS', (), reference_address='NUS University Hall')
    selected = tuple(t.search_result.listings[i].listing_id for i in (7, 9))
    answer = AgentStep(action="answer", reply="广告线索", listing_ids=selected)
    call = selected_comparison_call(answer, t)
    assert call.listing_ids[:2] == selected
    assert len(call.listing_ids) == 4
    assert set(call.listing_ids) <= t.observed_listing_ids
    t.observations = {"source": {"tool": "commute.check", "listing": {"listing_id": str(selected[0])}, "status": "unavailable", "preference_identity": state_identity(t.state)}}
    continued = selected_comparison_call(answer, t).listing_ids
    assert continued[0] == selected[1] and selected[0] not in continued
    assert len(continued) == 3  # prior failed attempt still consumes this pool's slot
    bad = answer.model_copy(update={"listing_ids": (uuid4(),)})
    assert selected_comparison_call(bad, t) is None
    t.allow_commute = False
    assert selected_comparison_call(answer, t) is None


def test_review_compaction_retains_one_full_child_and_does_not_mutate_raw_evidence():
    from copy import deepcopy

    from api.services.conversation_tool_view import model_observations_view
    child = {"source_id": "source-2-route-1", "listing": {"listing_id": "id", "title": "source"}, "status": "succeeded", "route": {"itineraries": [{"total_seconds": 1800, "legs": [{"route_name": "95", "start_time": "original", "from_name": "A", "to_name": "B"}]}]}}
    observations = {"source-2": {"route_observations": [child]}, "source-2-route-1": child}
    original = deepcopy(observations)
    view = model_observations_view(observations)
    assert observations == original
    assert "route" not in view["source-2"]["route_observations"][0]
    assert view["source-2-route-1"]["route"]["itineraries"][0]["total_seconds"] == 1800
    assert view["source-2-route-1"]["route"]["itineraries"][0]["legs"][0]["route_name"] == "95"
    assert "start_time" not in view["source-2-route-1"]["route"]["itineraries"][0]["legs"][0]


def test_large_index_schema_does_not_relax_runtime_observation_fences(inventory):
    from api.domain.conversation_agent import AgentStep
    from api.services.conversation_agent import validate_answer
    t = ConversationTools(ConversationContext(preferences=PreferenceState()), message="先看看广告", message_id="schema-fence")
    with Session(inventory) as session:
        t.execute(SearchHomes(tool="listings.search"), session=session, explicit_selection=True)
    source = "source-1"
    t.sources[source] = {}
    t.source_listing_ids[source] = set(t.observed_listing_ids)
    unknown = AgentStep(action="answer", reply="广告线索", citations=(source,), listing_ids=(uuid4(),))
    with pytest.raises(ValueError, match="LISTING_NOT_OBSERVED"):
        validate_answer(unknown, t)
    visible = next(iter(t.observed_listing_ids))
    answer = unknown.model_copy(update={"listing_ids": (visible,)})
    validate_answer(answer, t)
    t.observed_listing_ids.remove(visible)
    with pytest.raises(ValueError, match="LISTING_NOT_SHOWN_TO_MODEL"):
        validate_answer(answer, t)


def test_provider_failure_retains_state_identity_and_is_not_retried_by_closure(inventory, monkeypatch):
    from api.commute.providers import RouteProviderError
    from api.domain.conversation_agent import AgentStep
    from api.domain.preference_identity import state_identity
    from api.services import conversation_commutes
    from api.services.selection_commutes import selected_commute_coverage
    t = ConversationTools(ConversationContext(preferences=PreferenceState()), message="看通勤", message_id="failed-current", allow_commute=True)
    def fail(*a, **kw):
        raise RouteProviderError("ROUTE.PROVIDER_UNAVAILABLE")
    monkeypatch.setattr(conversation_commutes, "check_candidate_commute", fail)
    with Session(inventory) as session:
        t.execute(SearchHomes(tool="listings.search"), session=session, explicit_selection=True)
        selected = (t.search_result.listings[0].listing_id,)
        result = t.execute(CompareCommutes(tool="commute.compare", listing_ids=selected), session=session)
    child = result["route_observations"][0]
    assert child["preference_identity"] == state_identity(t.state)
    t.observations["source-1-route-1"] = {"tool": "commute.check", **child}
    answer = AgentStep(action="answer", reply="此次查询失败", listing_ids=selected)
    assert selected_commute_coverage(answer, t) == {str(selected[0]): "unavailable:ROUTE.PROVIDER_UNAVAILABLE"}

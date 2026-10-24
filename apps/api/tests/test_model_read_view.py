from copy import deepcopy

from api.services.conversation_tool_view import model_tool_view


def test_read_view_compacts_exact_quote_and_shared_authority_without_mutation():
    excerpt = "单人1200，双人1350。只限夫妇，不可养宠物。"
    raw = {"listings": [{"listing_id": str(i), "source_excerpt": excerpt,
        "offer_price_basis": {"text": "单人1200，双人1350。", "instruction": "按人数比较报价", "party_size": 2}}
        for i in range(2)]}
    saved = deepcopy(raw)
    view = model_tool_view(raw)
    assert raw == saved
    assert view["offer_price_instruction"] == "按人数比较报价"
    for row in view["listings"]:
        basis = row["offer_price_basis"]
        start, end = basis["source_excerpt_span"]
        assert row["source_excerpt"][start:end] == saved["listings"][0]["offer_price_basis"]["text"]
        assert "不可养宠物" in row["source_excerpt"]
        assert basis["party_size"] == 2
        assert "instruction" not in basis


def test_unique_quote_or_conflicting_instruction_is_never_discarded():
    raw = {"listings": [{"offer_price_basis": {"text": "仅限单人", "instruction": instruction}, "source_excerpt": "报价待核实"}
        for instruction in ("单人总价", "人均价") ]}
    view = model_tool_view(raw)
    assert "offer_price_instruction" not in view
    assert [r["offer_price_basis"] for r in view["listings"]] == [r["offer_price_basis"] for r in raw["listings"]]


def test_review_only_compacts_cards_after_selection_is_frozen():
    from api.services.conversation_tool_view import model_observations_view
    raw = {"source-1": {"listings": [{"listing_id": str(i), "source_excerpt": "restriction"} for i in range(12)], "next_offset": 12}}
    saved = deepcopy(raw)
    assert len(model_observations_view(raw)["source-1"]["listings"]) == 12
    view = model_observations_view(raw, selected_ids=("8", "10"))["source-1"]
    assert [r["listing_id"] for r in view["listings"]] == ["8", "10"]
    assert view["review_scope"]["unselected_cards_omitted"] == 10
    assert view["next_offset"] == 12
    assert raw == saved


def test_route_read_view_handles_singapore_midnight_without_renewing_measurement():
    from datetime import datetime

    from api.services.conversation_tool_view import model_tool_view
    raw = {"route": {"expires_at": "2026-10-24T17:36:14+00:00", "itineraries": []}}
    original = deepcopy(raw)
    # Sunday01:25 locally is Saturday17:25 UTC; expiry is still11minutes away.
    now = datetime.fromisoformat("2026-10-25T01:25:00+08:00")
    route = model_tool_view(raw, now=now)["route"]
    assert route["freshness_at_read"] == "current"
    assert route["remaining_validity_seconds"] == 674
    assert route["expires_at"] == "2026-10-25T01:36:14+08:00"
    assert datetime.fromisoformat(route["expires_at"]) == datetime.fromisoformat(raw["route"]["expires_at"])
    later = model_tool_view(raw, now=datetime.fromisoformat("2026-10-25T01:37:00+08:00"))["route"]
    assert later["freshness_at_read"] == "expired" and later["remaining_validity_seconds"] == 0
    assert raw == original


def test_naive_or_missing_expiry_never_becomes_current():
    from api.services.conversation_tool_view import model_tool_view
    for expiry in (None, "bad", "2026-10-25T12:00:00"):
        route = model_tool_view({"route": {"expires_at": expiry}})["route"]
        assert route["freshness_at_read"] == "unavailable"

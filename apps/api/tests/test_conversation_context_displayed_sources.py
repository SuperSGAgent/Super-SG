"""UI-displayed historical source ownership, independent of search recall/order."""
from copy import deepcopy

import pytest

from api.services.conversation_context import displayed_historical_rows


def payload(*, advisor=None, modern=True, **groups):
    recommendation = {
        "search_result": {"listings": [
            {"listing_id": str(i), "title": f"Source {i}"} for i in range(12)
        ]},
        "confirmed_matches": [], "needs_confirmation": [],
        **{field: [{"listing": {"listing_id": key}} for key in ids]
           for field, ids in groups.items()},
    }
    if modern:
        recommendation["advisor"] = advisor or {"candidate_ids": [], "action": "preview"}
        recommendation.setdefault("alternatives", [])
        recommendation.setdefault("preview", [])
    return {"recommendation": recommendation,
            **({"conversation_agent": {"version": "conversation-agent-v1", "final_answer_valid": True}}
               if modern else {})}


def ids(value):
    return [row["listing_id"] for row in displayed_historical_rows(value)]


def test_qualification_empty_shortlist_does_not_publish_first_five_raw_results():
    value = payload()
    value["recommendation"]["status"] = "no_results"
    value["recommendation"]["search_result"]["listings"] *= 33
    value["search_result"] = deepcopy(value["recommendation"]["search_result"])
    before = deepcopy(value)
    assert ids(value) == []
    assert value == before


def test_explicit_selection_beyond_raw_first_five_is_retained_without_neighbors():
    assert ids(payload(advisor={"candidate_ids": ["11", "7"], "action": "recommend"})) == ["11", "7"]


def test_card_groups_follow_current_ui_order_and_six_card_limit():
    value = payload(confirmed_matches=["9", "8"], alternatives=["7", "6"],
                    preview=["5", "4"], needs_confirmation=["3", "2"])
    assert ids(value) == ["9", "8", "7", "6", "5", "4"]


def test_explicit_delivered_selection_remains_visible_beyond_ui_card_limit():
    value = payload(advisor={"candidate_ids": ["2"], "action": "recommend"},
                    preview=["9", "8", "7", "6", "5", "4", "3"])
    assert ids(value) == ["9", "8", "7", "6", "5", "4", "2"]


def test_legacy_progressive_ui_cards_are_retained_in_order_with_three_card_limit():
    value = payload(modern=False, confirmed_matches=["8", "10"], needs_confirmation=["6", "5"])
    assert ids(value) == ["8", "10", "6"]


def test_legacy_explicit_empty_cards_are_not_permission_for_raw_search_rows():
    assert ids(payload(modern=False)) == []


def test_stored_rows_are_required_and_duplicate_cards_do_not_expand_ownership():
    value = payload(advisor={"candidate_ids": ["foreign", "9", "9"]},
                    preview=["foreign", "9", "9", "8"])
    assert ids(value) == ["9", "8"]


@pytest.mark.parametrize("modern", [True, False])
def test_explicitly_failed_draft_does_not_become_displayed_history(modern):
    value = payload(modern=modern, confirmed_matches=["8"])
    value["conversation_agent"] = {"final_answer_valid": False}
    assert ids(value) == []


def test_search_only_or_missing_payload_does_not_prove_displayed_recommendation():
    value = payload()
    value["recommendation"].pop("confirmed_matches")
    value["recommendation"].pop("needs_confirmation")
    value["recommendation"].pop("alternatives")
    value["recommendation"].pop("preview")
    value["recommendation"].pop("advisor")
    assert ids(value) == []
    assert ids({}) == []

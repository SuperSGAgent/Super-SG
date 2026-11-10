"""A new-options request must advance actual detail IDs, not only index hints."""
from types import SimpleNamespace
from uuid import UUID

import pytest
from test_advisor_ranking import inventory
from test_progressive_recommendations import _listing
from test_rental_progressive_contract import state

from api.domain.candidate_discovery import DiscoveryHistory, discovery_identity
from api.domain.conversation_agent import ConversationContext, SearchHomes
from api.domain.preference_identity import state_identity
from api.domain.search import ListingSearchRequest
from api.services.conversation_tools import ConversationTools
from api.services.rental_progressive_gate import current_plan, progressive_answer


def fixture(*, change=None, all_seen=False, advance=True):
    original = state(("budget.max_monthly_sgd", 1500, "hard", "预算1500"),
                     ("household.occupants", 1, "hard", "一个人住"))
    current = original
    if change == "soft":
        current = state(*[(p.field, p.value, p.strength, p.evidence_text) for p in original.values],
            ("priority", "comfort", "soft", "住得舒服一点"))
    elif change == "hard":
        current = state(("budget.max_monthly_sgd", 1400, "hard", "预算改1400"),
                        ("household.occupants", 1, "hard", "一个人住"))
    rows = tuple(_listing(eligibility="needs_confirmation", rent=1000+i).model_copy(update={
        "title": f"House {i}", "description": f"普通房单人{1000+i}/月，男女不限，无屋主同住。"})
        for i in range(30))
    old = rows if all_seen else rows[:12]
    history = DiscoveryHistory(preference_identity=discovery_identity(original),
        catalog_revision="old" if change == "catalog" else "current",
        detailed_listing_ids=tuple(row.listing_id for row in old))
    context = ConversationContext(preferences=current, discovery_history=(history,),
        historical_candidate_refs=tuple({"listing_id": str(row.listing_id), "previously_selected": "true"}
            for row in rows[:2]))
    tools = ConversationTools(context, message="还有其他的吗，有窗最好" if advance else "比较刚才那几套",
        message_id="fresh")
    tools.search_request = ListingSearchRequest()
    tools.search_result = inventory(*rows).model_copy(update={
        "projection": SimpleNamespace(catalog_revision="current")})
    tools.search_identity = state_identity(current)
    tools.search_diagnostics, tools.search_locality, tools.search_offer_default = {}, None, False
    tools.context_reset = change == "reset"
    return tools, rows, old


@pytest.mark.parametrize("change", [None, "soft"])
def test_more_and_soft_rerank_advance_twelve_real_detail_rows_and_fresh_shortlist(change):
    tools, rows, old = fixture(change=change)
    original_state = tools.state.model_dump()
    page = tools.search_page(SearchHomes(tool="listings.search"))
    old_ids = {row.listing_id for row in old}
    detail_ids = tuple(UUID(row["listing_id"]) for row in page["listings"])
    shortlist_ids = {UUID(row["listing_id"]) for row in page["exploration_candidates"]}
    assert detail_ids == tuple(row.listing_id for row in rows[12:24])
    assert not old_ids & set(detail_ids) and not old_ids & shortlist_ids
    assert tools.fresh_discovery_ids == tuple(row.listing_id for row in rows[12:])
    assert shortlist_ids and shortlist_ids <= {row.listing_id for row in rows[12:]}
    assert page["model_page_offset"] == 12 and page["next_offset"] == 24
    assert len(tools.search_result.listings) == 30  # Old comparison baselines retained internally.
    assert tools.baseline_listing_ids == tuple(row.listing_id for row in rows[:2])
    assert tools.state.model_dump() == original_state
    assert not tools.route_refs


@pytest.mark.parametrize("change", ["hard", "catalog", "reset"])
def test_changed_hard_query_catalog_or_reset_does_not_hide_previous_ads(change):
    tools, rows, _ = fixture(change=change)
    page = tools.search_page(SearchHomes(tool="listings.search"))
    assert tuple(UUID(row["listing_id"]) for row in page["listings"]) == tuple(
        row.listing_id for row in rows[:12])
    assert page["model_page_offset"] == 0
    assert tools.fresh_discovery_ids is None


def test_all_seen_scope_is_bounded_exhaustion_not_recycled_details():
    tools, rows, _ = fixture(all_seen=True)
    page = tools.search_page(SearchHomes(tool="listings.search"))
    assert not page["listings"] and not page["exploration_candidates"]
    assert page["inspected_rows"] == 0 and page["next_offset"] is None
    assert page["model_page_offset"] == len(rows)
    assert len(tools.search_result.listings) == len(rows)
    assert tools.fresh_discovery_ids == ()


def test_explicit_later_offset_still_filters_seen_ids_without_changing_rank():
    tools, rows, _ = fixture()
    page = tools.search_page(SearchHomes(tool="listings.search", offset=5))
    assert tuple(UUID(row["listing_id"]) for row in page["listings"]) == tuple(
        row.listing_id for row in rows[12:24])
    assert page["next_offset"] == 24


def test_ordinary_comparison_keeps_prior_rows_available():
    tools, rows, _ = fixture(advance=False)
    page = tools.search_page(SearchHomes(tool="listings.search"))
    assert tuple(UUID(row["listing_id"]) for row in page["listings"]) == tuple(
        row.listing_id for row in rows[:12])
    assert tools.fresh_discovery_ids is None


def test_continued_refinement_reexposes_current_rows_after_all_sources_read():
    tools, rows, _ = fixture(all_seen=True, advance=False)
    tools.comparison_continuation = True
    page = tools.search_page(SearchHomes(tool='listings.search'))
    assert page['model_page_offset'] == 0
    assert tuple(UUID(row['listing_id']) for row in page['listings']) == tuple(
        row.listing_id for row in rows[:12])
    assert {row.listing_id for row in rows[:12]} <= tools.observed_listing_ids
    assert tools.fresh_discovery_ids is None
    assert not tools.route_refs  # Source re-reading cannot reuse old commute proof.


def test_old_qualified_baselines_cannot_waive_actual_new_pool_source_gap():
    tools, rows, old = fixture(change="soft")
    pending = tuple(row.model_copy(update={"monthly_rent_sgd": None,
        "description": "普通房，单人入住，租金面议，男女不限，无屋主同住。"})
        for row in rows[12:])
    tools.search_result = tools.search_result.model_copy(update={"listings": (*old, *pending)})
    page = tools.search_page(SearchHomes(tool="listings.search"))
    assert not {row.listing_id for row in old} & {UUID(row["listing_id"]) for row in page["listings"]}
    assert all(tools.decision(row).eligibility == "eligible" for row in old)
    plan = current_plan(tools)
    assert plan.action == "verify_source" and not plan.eligible_ids
    assert set(plan.source_pending_ids) == {str(row.listing_id) for row in pending}
    answer = progressive_answer(tools)
    assert not answer.listing_ids and any(word in answer.reply for word in ("未确认", "不能确认"))
    assert tools.search_result.listings[:12] == old

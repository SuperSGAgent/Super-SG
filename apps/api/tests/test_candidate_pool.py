from types import SimpleNamespace
from uuid import uuid4

from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState, PreferenceValue
from api.services.candidate_pool import assessment, comparison_ids


def fixture_pool(count=8):
    state = PreferenceState(values=(
        PreferenceValue(field="household.occupants", value=1, strength="hard",
                        source_message_id="user", evidence_text="一人入住"),
        PreferenceValue(field="budget.max_monthly_sgd", value=1500, strength="hard",
                        source_message_id="user", evidence_text="总预算1500"),
    ))
    rows = [SimpleNamespace(listing_id=uuid4(), observation_id=uuid4(),
        title="普通房", description="单人1000/月。", monthly_rent_sgd=1000,
        hard_failure_reasons=()) for _ in range(count)]
    tools = SimpleNamespace(state=state, message="", search_identity=state_identity(state),
        search_result=SimpleNamespace(listings=rows), observations={},
        observed_listing_ids={r.listing_id for r in rows})
    return tools, rows


def observed(tools, row, *, status="within_reference_goal", failed=False):
    tools.observations[str(row.listing_id)] = {"tool": "commute.check",
        "preference_identity": state_identity(tools.state),
        "listing": {"listing_id": str(row.listing_id)},
        "measured_reference_route": not failed, "status": "unavailable" if failed else "succeeded",
        "reference_goal_comparison": status, "reference_minutes": None if failed else 24}


def test_one_draft_lead_expands_beyond_first_cards_without_new_quota():
    tools, rows = fixture_pool()
    late = rows[7].listing_id
    assert comparison_ids(SimpleNamespace(listing_ids=(late,)), tools) == (
        late, rows[0].listing_id, rows[1].listing_id, rows[2].listing_id)
    pool = assessment(tools)
    assert pool.total_candidates == 8 and pool.remaining_unmeasured == 8
    assert pool.disposition == "incomplete_comparison"


def test_unknown_prices_retained_but_known_conflicts_excluded_before_route_spend():
    tools, rows = fixture_pool(5)
    rows[0].monthly_rent_sgd = None
    rows[0].description = "普通房，租金面议。"
    rows[1].hard_failure_reasons = ("occupancy_conflict",)
    answer = SimpleNamespace(listing_ids=())
    assert comparison_ids(answer, tools) == tuple(r.listing_id for r in [rows[2], rows[3], rows[4], rows[0]])
    assert assessment(tools).remaining_unmeasured == 4


def test_unobserved_and_invalid_selection_never_become_route_authorization():
    tools, rows = fixture_pool()
    tools.observed_listing_ids = {rows[0].listing_id}
    assert comparison_ids(SimpleNamespace(listing_ids=(uuid4(),)), tools) == ()
    assert comparison_ids(SimpleNamespace(listing_ids=()), tools) == (rows[0].listing_id,)


def test_failed_checks_are_not_retried_and_remaining_budget_not_reset():
    tools, rows = fixture_pool()
    observed(tools, rows[0], failed=True)
    observed(tools, rows[1])
    assert comparison_ids(SimpleNamespace(listing_ids=(rows[0].listing_id,)), tools) == (rows[2].listing_id, rows[3].listing_id)
    a = assessment(tools)
    assert a.checked_routes == 2 and a.remaining_unmeasured == 6
    assert a.candidates[0].commute == "failed"
    assert a.candidates[1].doorstep_compliance == "unknown"
    assert a.candidates[1].current_availability == "not_checked"


def test_fallback_empty_incomplete_failed_and_over_goal_are_distinct_and_read_only():
    tools, _ = fixture_pool(0)
    assert assessment(tools).disposition == "empty_inventory"
    tools, rows = fixture_pool(2)
    before = tools.state.model_dump(mode="json")
    observed(tools, rows[0], status="over_reference_goal")
    assert assessment(tools).disposition == "incomplete_comparison"
    observed(tools, rows[1], failed=True)
    assert assessment(tools).disposition == "evidence_pending"
    observed(tools, rows[1], status="over_reference_goal")
    assert assessment(tools).disposition == "outside_reference_goal"
    assert before == tools.state.model_dump(mode="json")


def test_one_candidate_and_stale_route_do_not_invent_other_matches():
    tools, rows = fixture_pool(1)
    observed(tools, rows[0])
    assert assessment(tools).disposition == "reference_options"
    assert comparison_ids(SimpleNamespace(listing_ids=(rows[0].listing_id,)), tools) == ()
    tools.observations[str(rows[0].listing_id)]["preference_identity"] = "stale"
    assert assessment(tools).checked_routes == 0
    tools.search_identity = "stale"
    assert assessment(tools) is None


def test_continuation_advances_only_same_state_catalog_and_epoch():
    from api.domain.candidate_discovery import ComparisonHistory
    tools, rows = fixture_pool(8)
    tools.search_result.projection = SimpleNamespace(catalog_revision="catalog-A")
    tools.comparison_history = (ComparisonHistory(preference_identity=state_identity(tools.state),
        catalog_revision="catalog-A", listing_ids=tuple(r.listing_id for r in rows[:4])),)
    answer = SimpleNamespace(listing_ids=(rows[0].listing_id,))
    assert comparison_ids(answer, tools) == tuple(r.listing_id for r in rows[4:])
    assert assessment(tools).previously_checked_routes == 4
    assert assessment(tools).remaining_unmeasured == 4
    assert assessment(tools).checked_routes == 0  # historical work is not current measurements
    tools.search_result.projection.catalog_revision = "catalog-B"
    assert comparison_ids(answer, tools)[0] == rows[0].listing_id
    tools.search_result.projection.catalog_revision = "catalog-A"
    tools.context_reset = True
    assert comparison_ids(answer, tools)[0] == rows[0].listing_id


def test_all_known_conflicts_are_not_mislabelled_provider_failure_or_empty():
    tools, rows = fixture_pool(2)
    for row in rows:
        row.hard_failure_reasons = ("occupancy_conflict",)
    assert assessment(tools).disposition == "known_conflicts"
    assert comparison_ids(SimpleNamespace(listing_ids=()), tools) == ()


def test_model_view_preserves_known_and_unknown_landlord_facts_without_family_inference():
    from api.services.conversation_tool_view import model_tool_view
    payload = {"listings": [{"listing_id": "one", "landlord_resident": None,
        "source_excerpt": "Living with a family and two children"},
        {"listing_id": "two", "landlord_resident": False, "source_excerpt": "No landlord"}]}
    result = model_tool_view(payload)
    assert result["listings"][0]["landlord_resident"] is None
    assert result["listings"][1]["landlord_resident"] is False
    assert payload["listings"][0]["landlord_resident"] is None


def test_reference_qualifier_is_not_an_address_edit_or_arbitrary_centroid():
    from api.enrichment.domain import AddressResolution
    from api.services.location_references import DestinationReferenceLookup
    calls = []
    def resolve(query):
        calls.append(query)
        return AddressResolution(query_text=query, precision="unresolved", ambiguous=False, provider="onemap", provider_version="common-elastic-v2")
    lookup = DestinationReferenceLookup(SimpleNamespace(resolve=resolve))
    for original in ["City Hall MRT附近", "Novena一带", "Bugis MRT nearby"]:
        result = lookup.resolve(original)
        assert result.query_text == original
        assert "附近" not in calls[-1] and "一带" not in calls[-1] and "nearby" not in calls[-1]
    for original in ["18 Penhas Road附近", "City Hall MRT附近的9号楼", "未知小区附近"]:
        lookup.resolve(original)
        assert calls[-1] == original


def test_new_user_clarification_reopens_prior_work_without_changing_requirements():
    from api.domain.candidate_discovery import ComparisonHistory
    from api.domain.conversation_agent import ConversationContext, UpdatePreferences
    from api.services.conversation_tools import ConversationTools
    state = PreferenceState()
    history = (ComparisonHistory(preference_identity=state_identity(state),
        catalog_revision="catalog", listing_ids=(uuid4(),)),)
    tools = ConversationTools(ConversationContext(preferences=state, comparison_history=history),
        message="The occupant is female", message_id="clarification")
    tools.execute(UpdatePreferences(tool="preferences.propose", notes=("The occupant is female",)))
    assert tools.comparison_history == ()
    assert tools.state.values == state.values
    tools.comparison_history = history
    tools.execute(UpdatePreferences(tool="preferences.propose", notes=("The occupant is female",)))
    assert tools.comparison_history == history  # repeating the same report is not a new requirement


def test_nearby_leads_lead_exploration_with_one_coherent_price_tradeoff():
    tools, rows = fixture_pool(8)
    for row in rows[4:]:
        row.monthly_rent_sgd = None
        row.description = "普通房，租金面议。"
        row.match_reasons = (SimpleNamespace(code="DESTINATION_COARSE_HINT"),)
    answer = SimpleNamespace(listing_ids=())
    chosen = comparison_ids(answer, tools)
    assert chosen[:3] == tuple(r.listing_id for r in rows[4:7])
    assert chosen[3] in {r.listing_id for r in rows[:4]}
    answer.listing_ids = (rows[0].listing_id,)
    assert comparison_ids(answer, tools) == (rows[0].listing_id, *(r.listing_id for r in rows[4:7]))
    rows[4].hard_failure_reasons = ("occupancy_conflict",)
    assert rows[4].listing_id not in comparison_ids(answer, tools)

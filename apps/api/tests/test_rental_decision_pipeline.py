from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_candidate_pool import fixture_pool, observed

from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.rental_decision import (
    AdvertisedPriceField,
    decision_evidence,
    reported_roommate,
)
from api.services.candidate_pool import assessment, comparison_ids, shortlist_rows


def cooking_state(strength="hard", quote="必须能正常做晚饭"):
    return PreferenceState(values=(PreferenceValue(field="cooking.required", value=True,
        strength=strength, source_message_id="source", evidence_text=quote),))


def room(title="普通房", description="", price=None):
    return SimpleNamespace(listing_id=uuid4(), observation_id=uuid4(), title=title,
        description=description, monthly_rent_sgd=price, hard_failure_reasons=(),
        advisor_evidence=inspect_candidate(title=title, description=description,
            listing_type="room", metadata={}, lease_term=None))


@pytest.mark.parametrize("description", ["不可以煮", "No cooking allowed", "只能煮面汤类，不能煎炒炸"])
def test_known_cooking_conflict_has_exact_source_proof(description):
    r = room(description=description)
    d = decision_evidence(r, cooking_state())
    assert d.automatic_route == "excluded_known_conflict"
    for reason in d.restrictions:
        assert description[slice(*reason.span)] == reason.quote
        assert str(r.observation_id) in reason.reference


@pytest.mark.parametrize("description", ["煮饭规定未写", "可以煮饭", "不是不可以煮", "不再禁止做饭"])
def test_unknown_positive_and_negated_prohibition_are_not_excluded(description):
    assert decision_evidence(room(description=description), cooking_state()).automatic_route == "eligible_for_measurement"


def test_soft_cooking_and_multiple_room_policy_do_not_become_hard_exclusions():
    r = room(description="普通房不可煮，另外主人房可煮")
    assert decision_evidence(r, cooking_state()).automatic_route == "eligible_for_measurement"
    assert decision_evidence(room(description="不可煮"), cooking_state("soft")).automatic_route == "eligible_for_measurement"


def test_legacy_cooking_uses_same_aliases_and_cancellation_as_executed_search():
    legacy = PreferenceValue(field="policy.cooking", value="允许做饭", strength="hard",
        source_message_id="old", evidence_text="必须允许做饭")
    assert decision_evidence(room(description="不可煮"), PreferenceState(values=(legacy,))).automatic_route == "excluded_known_conflict"
    cancelled = PreferenceValue(field="cooking.required", value=False, strength="soft",
        source_message_id="new", evidence_text="不要求做饭")
    assert decision_evidence(room(description="不可煮"), PreferenceState(values=(legacy, cancelled))).automatic_route == "eligible_for_measurement"


@pytest.mark.parametrize("quote,message,valid", [
    ("恢复按刚才条件找", "恢复按刚才条件找", True),
    ("接着挑选房间", "接着挑选房间", True),
    ("继续找", "不要只保存继续找", True),
    ("预算1500", "预算1500", False),
    ("恢复按刚才条件找", "不要恢复按刚才条件找", False),
    ("继续找房", "如果继续找房会怎样？", False),
    ("核对刚才原文", "核对刚才原文，不要搜索", False),
    ("继续找房", "先暂停，再继续找房", False),
    ("resume searching", "Please resume searching", True),
    ("resume searching", "Do not resume searching", False),
    ("resume searching", "If we resume searching tomorrow", False),
    ("继续找房", "广告写着“继续找房”", False),
    ("继续找房", "她说继续找房", False),
    ("并不是要恢复搜索", "并不是要恢复搜索", False),
    ("恢复搜索", "并不是要恢复搜索", False),
    ("resume searching", "I am not asking you to resume searching", False),
    ("继续找房", "广告写着“继续找房”。现在继续找房", True),
])
def test_typed_resume_control_is_grounded_and_not_a_field_or_consultation(quote, message, valid):
    from api.domain.rental_followthrough import valid_resume_quote
    assert valid_resume_quote(quote, message) is valid


def test_native_business_resume_control_reaches_the_actual_staged_adapter():
    from api.domain.conversation_agent import ConversationContext
    from api.domain.rental_need_changes import RentalNeedChanges, business_action
    from api.services.conversation_tools import ConversationTools
    message = "接着挑选房间"
    call = business_action(RentalNeedChanges(resume_search_quote=message), message)
    t = ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id="resume")
    assert call.resume_search_quote == message
    assert t.execute(call)["status"] == "staged_not_committed"
    assert t.state.values == ()  # Execution control is not a renter fact.


def test_pause_allows_only_requested_owned_old_source_reads_not_discovery():
    from api.domain.conversation_agent import ConversationContext, ReadHome, SearchHomes
    from api.services.conversation_tools import ConversationTools
    old, other = uuid4(), uuid4()
    context = ConversationContext(preferences=PreferenceState(), search_paused=True,
        historical_candidate_refs=({"listing_id": str(old)},))
    t = ConversationTools(context, message="只核对刚才广告原文，不要新搜索", message_id="source")
    assert t.paused_source_read_allowed(ReadHome(tool="listings.detail", listing_id=old))
    assert not t.paused_source_read_allowed(ReadHome(tool="listings.detail", listing_id=other))
    assert not t.paused_source_read_allowed(SearchHomes(tool="listings.search"))
    t.message = "先暂停，只保存预算1500，不要核对原文"
    assert not t.paused_source_read_allowed(ReadHome(tool="listings.detail", listing_id=old))


@pytest.mark.parametrize("report", ["屋主是男生", "如果我是男生呢？", "假设我们是两个女生", "朋友说男生房便宜"])
def test_occupant_report_does_not_infer_from_landlord_hypothesis_or_other_people(report):
    assert reported_roommate((report,)) is None


def test_confirmed_literal_roommate_report_prevents_wasting_measurement_on_known_conflict():
    tools, rows = fixture_pool(5)
    tools.user_reports = ("我一个女生在学校上课，预算1400",)
    rows[0].title, rows[0].description = "普通房招一位男生", ""
    rows[0].observation_id = uuid4()
    assert rows[0].listing_id not in comparison_ids(SimpleNamespace(listing_ids=()), tools)
    assert assessment(tools).candidates == ()  # no route was invented
    assert decision_evidence(rows[0], tools.state, reports=tools.user_reports).restrictions[0].condition == "roommate_occupant"


def test_latest_actual_report_wins_but_same_report_contradiction_remains_unknown():
    assert reported_roommate(("我一个女生", "我是男生")) == "male"
    assert reported_roommate(("我一个女生，我是男生",)) is None
    assert reported_roommate(("我一个女生", "广告说，我是男生")) == "female"
    assert reported_roommate(("我一个女生", "如果我是男生呢？")) == "female"


def test_poster_to_sibling_correction_does_not_keep_posters_attribute():
    assert reported_roommate(("我是男生，自己住", "更正，是替妹妹找房")) is None
    assert reported_roommate(("我是男生，自己住", "更正，是替妹妹找房", "实际入住者是一个女生"),
        accepted=("我是男生，预算1400",)) == "female"
    assert reported_roommate(("还有其他的吗",), accepted=("我是男生，预算1400", "替妹妹找房")) is None


def test_hypothetical_helping_a_relative_does_not_change_current_occupant():
    assert reported_roommate(("我是男生", "如果替妹妹找房需要什么条件？")) == "male"


def test_explicit_two_female_occupants_are_not_inferred_from_kinship_alone():
    assert reported_roommate(("我和妹妹两个女生共同住一间",)) == "female"
    assert reported_roommate(("帮妹妹找房",)) is None


def test_accepted_source_evidence_survives_compact_dialogue_window():
    state = PreferenceState(values=(PreferenceValue(field="budget.max_monthly_sgd", value=1400,
        strength="hard", source_message_id="original", evidence_text="我一个女生，预算1400"),))
    # Full owned history is supplied independently of the compact prompt and
    # of the budget field's decontextualized evidence snippet.
    assert decision_evidence(room(title="限男生"), state,
        reports=("我一个女生，预算1400", "还有别的吗")).automatic_route == "excluded_known_conflict"
    absent = decision_evidence(room(title="限男生"), state, reports=("还有别的吗",))
    assert absent.eligibility == "needs_clarification"
    assert any(c.topic == "occupant_gender" and c.outcome == "needs_user" for c in absent.conditions)


@pytest.mark.parametrize("report", ["我是一个女生", "我一个女生", "我们是两个女生"])
def test_literal_count_and_copula_variants(report):
    assert reported_roommate((report,)) == "female"


@pytest.mark.parametrize("description", ["female only", "不限男生", "不招男生", "并非只招男生"])
def test_negated_or_compatible_occupancy_is_not_misread_as_male_only(description):
    r = room(description=description)
    assert decision_evidence(r, PreferenceState(), reports=("我是一个女生",)).automatic_route == "eligible_for_measurement"


def test_normalized_price_is_retained_but_not_promoted_to_party_monthly_total():
    r = room(description="两人可以住，租金面议")
    r.advertised_price_fields = (AdvertisedPriceField(field="monthly_rent_sgd", amount=1650,
        status="PRESENT", reference=f"observation:{r.observation_id}:monthly_rent_sgd"),)
    d = decision_evidence(r, PreferenceState())
    assert d.advertised_fields[0].amount == 1650
    assert d.comparable_monthly_total is None
    assert d.price_status == "party_or_period_unknown"
    assert "normalized_amount_with_negotiable_source_price" in d.price_issues


def test_same_scope_price_disagreement_is_conflict_not_merely_missing_price():
    r = room(description="单人每月1200")
    r.advertised_price_fields = (AdvertisedPriceField(field="monthly_rent_sgd", amount=1500,
        status="PRESENT", reference="observation:monthly_rent_sgd"),)
    d = decision_evidence(r, PreferenceState())
    assert d.price_status == "conflict"
    assert d.advertised_fields[0].amount == 1500 and d.offers[0].monthly_total == 1200


def test_no_confirmed_fit_keeps_unresolved_candidates_not_an_empty_inventory():
    from test_advisor_ranking import inventory
    from test_progressive_recommendations import _listing

    from api.domain.conversation_agent import AgentStep, ConversationContext
    from api.domain.preference_identity import state_identity
    from api.services.conversation_agent import validate_answer
    from api.services.conversation_tools import ConversationTools
    t = ConversationTools(ConversationContext(preferences=PreferenceState()), message="有合适的吗", message_id="unknown")
    t.search_result = inventory(_listing(eligibility="needs_confirmation", rent=1300).model_copy(update={"advisor_group": "pending"}))
    t.search_identity = state_identity(t.state)
    validate_answer(AgentStep(action="answer", intent="no_suitable_candidates", reply="当前已读线索尚无已核实完全符合的，不代表市场无房。"), t)
    assert assessment(t).total_candidates == 1 and assessment(t).remaining_unmeasured == 1
    validate_answer(AgentStep(action="answer", intent="preview", reply="已读线索缺报价证据，尚不能确认合适。"), t)


def test_invalid_internal_diagnostics_cannot_be_persisted_as_a_successful_public_response():
    from unittest.mock import MagicMock

    from pydantic import ValidationError

    from api.services.rental_preferences import RentalPreferenceService
    session = MagicMock()
    trace = {"model_calls": 1, "tool_calls": 0, "tool_attempts": 0, "total_tokens": 100,
        "final_answer_valid": True, "rental_decision_summary": {"private_internal": True}}
    with pytest.raises(ValidationError):
        RentalPreferenceService(session).add_response_data(workflow_run_id=uuid4(), additions={"conversation_agent": trace})
    session.scalar.assert_not_called()
    session.flush.assert_not_called()


def test_internal_price_evidence_does_not_break_legacy_persisted_search_readers():
    from test_progressive_recommendations import _listing

    from api.domain.search import SearchListing
    r = _listing(eligibility="needs_confirmation", rent=1300).model_copy(update={
        "advertised_price_fields": (AdvertisedPriceField(field="monthly_rent_sgd", amount=1300,
            status="PRESENT", reference="observation:normalized"),)})
    assert r.advertised_price_fields
    payload = r.model_dump(mode="json")
    assert "advertised_price_fields" not in payload
    assert SearchListing.model_validate(payload).advertised_price_fields == ()


def test_offer_identity_party_period_and_span_remain_distinct():
    r = room(description="单人每月900；两个人住1280一个月", price=Decimal(1280))
    d = decision_evidence(r, PreferenceState())
    assert len(d.offers) == 2
    assert len({o.offer_id for o in d.offers}) == 2
    assert {(o.occupants, o.monthly_total) for o in d.offers} == {(1, Decimal(900)), (2, Decimal(1280))}
    assert all(o.source_spans for o in d.offers)


def test_source_conflicts_and_unproved_required_cooking_are_not_automatically_routed():
    tools, rows = fixture_pool(8)
    tools.state = PreferenceState(values=(*tools.state.values, *cooking_state().values))
    from api.domain.preference_identity import state_identity
    tools.search_identity = state_identity(tools.state)
    for r in rows:
        r.title, r.description, r.observation_id = "普通房", "", uuid4()
    rows[0].description = "不可煮"
    shortlist = shortlist_rows(tools)
    assert rows[0] not in shortlist
    assert rows[1] not in shortlist
    # Unknown evidence stays in retrieval, not a false suitability exclusion;
    # routing cannot resolve an unknown required cooking policy.
    assert rows[1] in tools.search_result.listings
    assert decision_evidence(rows[1], tools.state).eligibility == "needs_clarification"
    assert rows[0].listing_id not in comparison_ids(SimpleNamespace(listing_ids=(rows[0].listing_id,)), tools)


def test_all_retrieved_rows_can_supply_shortlist_not_only_first_twelve_or_ninety_six():
    tools, rows = fixture_pool(110)
    for r in rows:
        r.monthly_rent_sgd = None
        r.description = "普通房，租金面议。"
    rows[100].monthly_rent_sgd = Decimal(1300)
    rows[100].description = "单人1300/月。"
    assert shortlist_rows(tools)[0] is rows[100]
    # Actual adapter must expose this ID before any route execution.
    tools.observed_listing_ids = {rows[0].listing_id}
    assert rows[100].listing_id not in comparison_ids(SimpleNamespace(listing_ids=()), tools)


def test_soft_preference_change_does_not_discard_internal_cards_that_user_never_saw():
    from api.domain.candidate_discovery import DiscoveryHistory, discovery_identity
    tools, rows = fixture_pool(12)
    tools.search_result.projection = SimpleNamespace(catalog_revision="current")
    tools.discovery_advance = True
    tools.discovery_history = (DiscoveryHistory(preference_identity=discovery_identity(tools.state),
        catalog_revision="current", detailed_listing_ids=tuple(r.listing_id for r in rows[:8])),)
    assert [r.listing_id for r in shortlist_rows(tools)] == [r.listing_id for r in rows[:4]]
    assert comparison_ids(SimpleNamespace(listing_ids=()), tools) == tuple(r.listing_id for r in rows[:4])
    tools.search_result.projection.catalog_revision = "changed"
    assert shortlist_rows(tools)[0].listing_id == rows[0].listing_id


def test_enough_measured_comparable_options_has_explicit_non_optimality_stop():
    tools, rows = fixture_pool(8)
    observed(tools, rows[0])
    observed(tools, rows[1])
    a = assessment(tools)
    from api.services.candidate_pool import assess_execution, comparison_delivery_status

    # Two measurements alone cannot manufacture sufficient authorized coverage.
    # This fixture supplies no worklist or observed execution stop.
    assert a.stop_reason is None
    status = comparison_delivery_status(tools)
    assert status.status == "partial"
    assert status.reason == "comparison_evidence_incomplete"
    assert status.scope == "current_authorized_worklist_not_global_optimum"
    assert a.remaining_unmeasured == 6
    assert all(c.doorstep_compliance == "unknown" for c in a.candidates)
    assert all(c.current_availability == "not_checked" for c in a.candidates)
    allowance = {"extended": False, "seconds_remaining": 30, "tokens_remaining": 20000,
        "final_author_available": True, "control_allows_work": True}
    assert assess_execution(tools, tools_remaining=2, **allowance).action == "advance"
    exhausted = assess_execution(tools, tools_remaining=0, **allowance)
    assert exhausted.action == "compose" and exhausted.reason == "tool_budget_reserved"
    assert comparison_delivery_status(tools).status == "partial"


def test_insufficient_evidence_advances_only_distinct_unattempted_items_inside_budget():
    tools, rows = fixture_pool(8)
    for r in rows[:4]:
        r.monthly_rent_sgd = None
        r.description = "普通房，租金面议。"
        observed(tools, r)
    assert comparison_ids(SimpleNamespace(listing_ids=()), tools) == ()
    tools.exploration_extended = True
    assert comparison_ids(SimpleNamespace(listing_ids=()), tools) == tuple(r.listing_id for r in rows[4:])
    assert assessment(tools).comparable_reference_options == 0


@pytest.mark.parametrize("remaining,action", [(22, "advance"), (20, "advance"), (19, "compose"), (8, "compose")])
def test_exploration_gate_is_reachable_inside_existing_thirty_second_budget(remaining, action):
    from api.services.candidate_pool import exploration_gate
    tools, rows = fixture_pool(8)
    rows[0].monthly_rent_sgd = None
    rows[0].description = "普通房，租金面议。"
    observed(tools, rows[0])
    gate = exploration_gate(assessment(tools), extended=False, tools_remaining=3,
        seconds_remaining=remaining, tokens_remaining=20000, final_author_available=True,
        control_allows_work=True)
    assert gate.action == action


@pytest.mark.parametrize("override", [{"extended": True}, {"tools_remaining": 1}, {"tokens_remaining": 9000},
    {"final_author_available": False}, {"control_allows_work": False}])
def test_exploration_never_expands_limits_or_ignores_pause(override):
    from api.services.candidate_pool import exploration_gate
    tools, _ = fixture_pool(8)
    kwargs = {"extended": False, "tools_remaining": 3, "seconds_remaining": 25,
        "tokens_remaining": 20000, "final_author_available": True, "control_allows_work": True}
    kwargs.update(override)
    assert exploration_gate(assessment(tools), **kwargs).action == "compose"


def test_compact_model_view_retains_price_authority_and_restriction_proof():
    from api.services.conversation_tool_view import model_tool_view
    r = room(description="不可煮")
    d = decision_evidence(r, cooking_state()).model_dump(mode="json")
    payload = {"exploration_candidates": [{"listing_id": str(r.listing_id), "rental_decision": d}]}
    compact = model_tool_view(payload)["exploration_candidates"][0]["rental_decision"]
    assert compact["restrictions"] == d["restrictions"]
    assert compact["automatic_route"] == d["automatic_route"]
    assert payload["exploration_candidates"][0]["rental_decision"] == d


def test_compact_shortlist_deduplicates_cards_not_price_or_restriction_evidence():
    import json
    from copy import deepcopy

    from api.services.conversation_tool_view import model_tool_view
    r = room(description="单人每月1200，不可煮")
    r.advertised_price_fields = (AdvertisedPriceField(field="monthly_rent_sgd", amount=1500,
        status="PRESENT", reference="observation:raw-price"),)
    decision = decision_evidence(r, cooking_state()).model_dump(mode="json")
    card = {"listing_id": str(r.listing_id), "observation_id": str(r.observation_id),
        "rental_decision": decision, "offer_price_basis": {"source_offers": [{"monthly_total": "1200"}],
            "instruction": "Source amounts are not automatically party-month prices."}}
    raw = {"listings": [card], "exploration_candidates": [deepcopy(card)]}
    original = deepcopy(raw)
    view = model_tool_view(raw)
    assert raw == original
    assert view["exploration_candidates"] == []
    assert view["exploration_candidate_ids"] == [str(r.listing_id)]
    value = view["listings"][0]["rental_decision"]
    assert value["advertised_fields"][0]["amount"] == "1500"
    assert value["offers"] == decision["offers"]
    assert value["restrictions"] == decision["restrictions"]
    assert value["price_issues"] == decision["price_issues"]
    assert len(json.dumps(view)) < len(json.dumps(raw))


@pytest.mark.parametrize("message,allowed", [
    ("虽然不能煮，我还是想查一下这套到学校的通勤", True),
    ("虽然不能煮，先不要查通勤", False), ("帮我查通勤30分钟内可以煮饭的房间", False),
    ("比如虽然不能煮也想算通勤，这种情况怎么办", False)])
def test_conflict_inspection_requires_a_real_current_request_not_a_planner_label(message, allowed):
    from api.domain.rental_decision import explicit_conflict_inspection
    assert explicit_conflict_inspection(message) is allowed


@pytest.mark.parametrize("explicit", [False, True])
def test_actual_single_item_tool_cannot_bypass_admission_but_explicit_inspection_is_allowed(monkeypatch, explicit):
    from test_advisor_ranking import inventory
    from test_progressive_recommendations import _listing

    from api.domain.conversation_agent import (
        CheckCommute,
        ConversationContext,
        ReadHome,
    )
    from api.domain.preference_identity import state_identity
    from api.services import conversation_commutes
    from api.services.conversation_tools import ConversationTools
    row = _listing(eligibility="needs_confirmation", rent=1300).model_copy(update={"description": "不可煮"})
    state = cooking_state()
    message = "虽然不能煮，我还是想查一下这套到学校的通勤" if explicit else "找能正常做饭的房间"
    t = ConversationTools(ConversationContext(preferences=state), message=message,
        message_id="single", user_id="owner", task_id=uuid4())
    t.search_result = inventory(row)
    t.search_identity = state_identity(state)
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        if isinstance(call, ReadHome):
            return {"status": "succeeded", "listing": self.decision_card(row, detail=True)}
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, "execute", execute)
    calls = []
    def check(*args, **kwargs):
        calls.append(kwargs["listing_id"])
        return {"status": "succeeded"}
    monkeypatch.setattr(conversation_commutes, "check_candidate_commute", check)
    result = t.execute(CheckCommute(tool="commute.check", listing_id=row.listing_id))
    assert len(calls) == int(explicit)
    if not explicit:
        assert result["provider_attempted"] is False
    else:
        assert result["inspection_only"] is True


def test_actual_batch_tool_filters_conflicts_before_any_provider_call(monkeypatch):
    from test_advisor_ranking import inventory
    from test_progressive_recommendations import _listing

    from api.domain.conversation_agent import CompareCommutes, ConversationContext
    from api.domain.preference_identity import state_identity
    from api.domain.search import ListingSearchRequest
    from api.services import conversation_commutes
    from api.services.conversation_tools import ConversationTools
    state = cooking_state()
    t = ConversationTools(ConversationContext(preferences=state), message="我一个女生需要做饭",
        message_id="literal", user_id="owner", task_id=uuid4(), allow_commute=True)
    rows = tuple(_listing(eligibility="needs_confirmation", rent=1200).model_copy(update={"title": title, "description": description})
        for title, description in [("限男生普通房", "可煮"), ("普通房", "不可煮"), ("普通房", "可煮")])
    t.search_result = inventory(*rows)
    t.search_request = ListingSearchRequest()
    t.search_identity = state_identity(state)
    t.observed_listing_ids.update(r.listing_id for r in rows)
    t.comparison_providers = (object(), object())
    calls = []
    def check(*args, **kwargs):
        calls.append(kwargs["listing_id"])
        return {"status": "succeeded"}
    monkeypatch.setattr(conversation_commutes, "check_candidate_commute", check)
    result = t.execute(CompareCommutes(tool="commute.compare", listing_ids=tuple(r.listing_id for r in rows)))
    assert calls == [rows[2].listing_id]
    assert len(result["excluded_before_measurement"]) == 2
    assert len(result["route_observations"]) == 1
    assert t.state == state  # no silent preference adjustment


def test_actual_search_view_exposes_full_pool_shortlist_with_owned_source_ids():
    from test_advisor_ranking import inventory
    from test_progressive_recommendations import _listing

    from api.domain.conversation_agent import ConversationContext, SearchHomes
    from api.domain.preference_identity import state_identity
    from api.domain.search import ListingSearchRequest
    from api.services.conversation_tools import ConversationTools
    t = ConversationTools(ConversationContext(preferences=fixture_pool(0)[0].state),
        message="找房", message_id="owned-view")
    rows = tuple(_listing(eligibility="needs_confirmation", rent=1200).model_copy(update={"monthly_rent_sgd": None, "description": "普通房，租金面议。"})
                 for _ in range(100))
    best = _listing(eligibility="needs_confirmation", rent=1300)
    t.search_result = inventory(*rows, best)
    t.search_request = ListingSearchRequest()
    t.search_identity = state_identity(t.state)
    t.search_diagnostics, t.search_locality, t.search_offer_default = {}, None, False
    result = t.search_page(SearchHomes(tool="listings.search"))
    assert str(best.listing_id) not in {r["listing_id"] for r in result["candidate_index"]}
    assert str(best.listing_id) in {r["listing_id"] for r in result["exploration_candidates"]}
    assert best.listing_id in t.observed_listing_ids


def test_nearer_pending_tradeoff_is_auditable_but_not_a_proven_dominance_rejection():
    from api.domain.conversation_agent import AgentStep
    from api.domain.preference_identity import state_identity
    from api.services.candidate_pool import unaddressed_priority_tradeoffs
    tools, rows = fixture_pool(3)
    tools.state = PreferenceState(values=(*tools.state.values, PreferenceValue(field="priority", value="commute", strength="soft",
        source_message_id="priority", evidence_text="近学校最重要"),))
    tools.search_identity = state_identity(tools.state)
    rows[0].monthly_rent_sgd = None
    rows[0].description = "普通房，租金面议。"
    for r in rows:
        observed(tools, r)
    tools.observations[str(rows[0].listing_id)]["reference_minutes"] = 12
    tools.source_listing_ids = {"whole-batch": {r.listing_id for r in rows}, "near-child": {rows[0].listing_id}}
    a = assessment(tools)
    assert a.comparable_reference_options == 2
    assert a.nearer_pending_ids == (str(rows[0].listing_id),)
    assert a.stop_reason != "enough_comparable_reference_options"
    answer = AgentStep(action="answer", intent="preview", reply="先看较远的两套。",
        listing_ids=(rows[1].listing_id, rows[2].listing_id), citations=("whole-batch",))
    assert unaddressed_priority_tradeoffs(answer, tools) == (str(rows[0].listing_id),)
    assert unaddressed_priority_tradeoffs(answer.model_copy(update={"listing_ids": (rows[0].listing_id, rows[1].listing_id)}), tools) == ()
    # Alternatively the author can discuss the measured nearer lead without
    # pretending its unknown price is suitable; travel grounding runs first.
    from api.commute.answer_contracts import TravelReference
    assert unaddressed_priority_tradeoffs(answer.model_copy(update={"travel_references": (TravelReference(
        text="较近的参考约12分钟，但租价未明", kind="verified_measurement", minutes=12, source="near-child"),)}), tools) == ()

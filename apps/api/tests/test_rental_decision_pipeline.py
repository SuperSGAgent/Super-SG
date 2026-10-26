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


def test_contradictory_occupant_reports_remain_unknown_not_silent_identity_selection():
    assert reported_roommate(("我一个女生", "我是男生")) is None


def test_accepted_source_evidence_survives_compact_dialogue_window():
    state = PreferenceState(values=(PreferenceValue(field="budget.max_monthly_sgd", value=1400,
        strength="hard", source_message_id="original", evidence_text="我一个女生，预算1400"),))
    assert decision_evidence(room(title="限男生"), state, reports=("还有别的吗",)).automatic_route == "excluded_known_conflict"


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


def test_unknown_candidates_do_not_authorize_formal_no_suitable_disposition():
    from test_advisor_ranking import inventory
    from test_progressive_recommendations import _listing

    from api.domain.conversation_agent import AgentStep, ConversationContext
    from api.domain.preference_identity import state_identity
    from api.services.conversation_agent import validate_answer
    from api.services.conversation_tools import ConversationTools
    t = ConversationTools(ConversationContext(preferences=PreferenceState()), message="有合适的吗", message_id="unknown")
    t.search_result = inventory(_listing(eligibility="needs_confirmation", rent=1300).model_copy(update={"advisor_group": "pending"}))
    t.search_identity = state_identity(t.state)
    with pytest.raises(ValueError, match="UNRESOLVED_CANDIDATES"):
        validate_answer(AgentStep(action="answer", intent="no_suitable_candidates", reply="未找到合适的。"), t)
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


def test_source_conflicts_are_removed_before_shortlist_but_unknowns_preserved():
    tools, rows = fixture_pool(8)
    tools.state = cooking_state()
    from api.domain.preference_identity import state_identity
    tools.search_identity = state_identity(tools.state)
    for r in rows:
        r.title, r.description, r.observation_id = "普通房", "", uuid4()
    rows[0].description = "不可煮"
    shortlist = shortlist_rows(tools)
    assert rows[0] not in shortlist
    assert rows[1] in shortlist
    assert rows[0].listing_id not in comparison_ids(SimpleNamespace(listing_ids=(rows[0].listing_id,)), tools)


def test_all_retrieved_rows_can_supply_shortlist_not_only_first_twelve_or_ninety_six():
    tools, rows = fixture_pool(110)
    for r in rows:
        r.monthly_rent_sgd = None
    rows[100].monthly_rent_sgd = Decimal(1300)
    assert shortlist_rows(tools)[0] is rows[100]
    # Actual adapter must expose this ID before any route execution.
    tools.observed_listing_ids = {rows[0].listing_id}
    assert rows[100].listing_id not in comparison_ids(SimpleNamespace(listing_ids=()), tools)


def test_enough_measured_comparable_options_has_explicit_non_optimality_stop():
    tools, rows = fixture_pool(8)
    observed(tools, rows[0])
    observed(tools, rows[1])
    a = assessment(tools)
    assert a.stop_reason == "enough_comparable_reference_options"
    assert a.remaining_unmeasured == 6
    assert all(c.doorstep_compliance == "unknown" for c in a.candidates)


def test_insufficient_evidence_advances_only_distinct_unattempted_items_inside_budget():
    tools, rows = fixture_pool(8)
    for r in rows[:4]:
        r.monthly_rent_sgd = None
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
    assert model_tool_view(payload)["exploration_candidates"][0]["rental_decision"] == d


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
    t = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message="找房", message_id="owned-view")
    rows = tuple(_listing(eligibility="needs_confirmation", rent=1200).model_copy(update={"monthly_rent_sgd": None})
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


def test_near_priority_cannot_be_satisfied_by_a_batch_citation_that_hides_nearer_pending_offer():
    from api.domain.conversation_agent import AgentStep
    from api.domain.preference_identity import state_identity
    from api.services.candidate_pool import validate_priority_tradeoff
    tools, rows = fixture_pool(3)
    tools.state = PreferenceState(values=(PreferenceValue(field="priority", value="commute", strength="soft",
        source_message_id="priority", evidence_text="近学校最重要"),))
    tools.search_identity = state_identity(tools.state)
    rows[0].monthly_rent_sgd = None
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
    with pytest.raises(ValueError, match="NEARER_PENDING_TRADEOFF"):
        validate_priority_tradeoff(answer, tools)
    validate_priority_tradeoff(answer.model_copy(update={"listing_ids": (rows[0].listing_id, rows[1].listing_id)}), tools)
    # Alternatively the author can discuss the measured nearer lead without
    # pretending its unknown price is suitable; travel grounding runs first.
    from api.commute.answer_contracts import TravelReference
    validate_priority_tradeoff(answer.model_copy(update={"travel_references": (TravelReference(
        text="较近的参考约12分钟，但租价未明", kind="verified_measurement", minutes=12, source="near-child"),)}), tools)

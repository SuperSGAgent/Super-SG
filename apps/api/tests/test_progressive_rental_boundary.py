"""Independent raw-ad gold across personalized and factual execution boundaries."""
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_rental_decision_pipeline import room
from test_rental_evidence_preview import measured_pool
from test_rental_progressive_contract import state

from api.domain.conversation_agent import AgentStep, CompareCommutes
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.rental_decision import decision_evidence
from api.services.conversation_tools import ConversationTools
from api.services.rental_evidence_preview import observed_preview
from api.services.rental_progressive_gate import (
    current_plan,
    progressive_answer,
    validate_personalized_selection,
)


def boundary(source, prefs=None, *, reports=()):
    prefs = prefs or PreferenceState()
    row = room(title="Alpha House", description=source, price=Decimal(1300))
    tools = SimpleNamespace(state=prefs, original=prefs,
        message="请继续按我的要求比较房源", search_is_partial=False,
        search_result=SimpleNamespace(listings=(row,), projection=None),
        search_identity=state_identity(prefs), observed_listing_ids={row.listing_id},
        historical_listing_ids=set(), baseline_listing_ids=(),
        progressive_question_history=(), context_reset=False)
    tools.decision = lambda candidate: decision_evidence(candidate, tools.state, reports=reports)
    return tools, row


@pytest.mark.parametrize("intent", ["preview", "advise", "ask", "recommend"])
@pytest.mark.parametrize("source,prefs,reports", [
    ("只招女生", None, ("我是男生",)),
    ("只招女生", None, ()),
    ("只限一人", state(("household.occupants", 2, "hard", "两个人住")), ()),
    ("不可煮", state(("cooking.required", True, "hard", "必须做饭")), ()),
    ("与屋主同住", None, ()),
])
def test_all_intents_reject_raw_conflicts_or_unanswered_material_rules(intent, source, prefs, reports):
    tools, row = boundary(source, prefs, reports=reports)
    # Do not use precomputed hard_failure_reasons as the oracle.
    assert not row.hard_failure_reasons
    answer = AgentStep(action="answer", intent=intent, reply="这条可以优先考虑。",
        listing_ids=(row.listing_id,))
    with pytest.raises(ValueError, match="ELIGIBILITY"):
        validate_personalized_selection(answer, tools)


@pytest.mark.parametrize("intent", ["preview", "advise", "ask", "recommend"])
def test_omitting_ids_cannot_turn_named_restricted_house_into_safe_prose(intent):
    tools, _ = boundary("只招女生", reports=("我是男生",))
    answer = AgentStep(action="answer", intent=intent,
        reply="Alpha House可以优先考虑，另一条可以稍后看。")
    with pytest.raises(ValueError, match="ELIGIBILITY"):
        validate_personalized_selection(answer, tools)


@pytest.mark.parametrize("intent", ["preview", "advise", "ask", "recommend"])
def test_safe_selected_id_does_not_launder_mixed_restricted_suggestion(intent):
    tools, _ = boundary("只招女生", reports=("我是男生",))
    safe = room(title="Beta House", description="男女不限，无屋主同住", price=Decimal(1300))
    tools.search_result.listings += (safe,)
    tools.observed_listing_ids.add(safe.listing_id)
    answer = AgentStep(action="answer", intent=intent,
        reply="Beta House和Alpha House都可以优先考虑。", listing_ids=(safe.listing_id,))
    with pytest.raises(ValueError, match="ELIGIBILITY"):
        validate_personalized_selection(answer, tools)


def test_actual_scoped_source_inspection_is_not_personal_qualification():
    tools, row = boundary("只招女生", reports=("我是男生",))
    other = room(title="Beta House", description="只招女生", price=Decimal(1300))
    tools.search_result.listings += (other,)
    tools.observed_listing_ids.add(other.listing_id)
    tools.historical_listing_ids = {row.listing_id, other.listing_id}
    tools.baseline_listing_ids = (row.listing_id, other.listing_id)
    tools.message = "暂停，只核对第一套广告原文。"
    validate_personalized_selection(AgentStep(action="answer", intent="preview",
        reply="以下仅核对第一套原文，不作适合推荐。", listing_ids=(row.listing_id,)), tools)
    with pytest.raises(ValueError, match="ELIGIBILITY"):
        validate_personalized_selection(AgentStep(action="answer", intent="preview",
            reply="第二套也可以。", listing_ids=(other.listing_id,)), tools)


@pytest.mark.parametrize("source,prefs", [
    ("只招女生", None),
    ("做饭规定未说明", state(("cooking.required", True, "hard", "必须做饭"))),
])
def test_no_provider_dispatch_for_unresolved_person_or_property(source, prefs):
    tools, row = boundary(source, prefs)
    tools.user_id, tools.task_id = "owned-user", uuid4()
    tools.search_request = SimpleNamespace(destination_anchors=())
    tools.comparison_providers = (SimpleNamespace(), SimpleNamespace())
    tools.comparison_seconds_budget = 15
    tools.comparison_deadline = None
    tools.comparison_control = None
    tools.allow_commute = True
    tools.route_admission = {}
    # Empty admitted pool must never enter check_candidate_commute/providers.
    tools.observed_listing_ids = {row.listing_id}
    tools.observations = {}
    result = ConversationTools.execute(tools, CompareCommutes(tool="commute.compare"))
    assert not result["route_observations"]
    assert result["excluded_before_measurement"]


def test_unrestricted_alternative_avoids_unnecessary_personal_question():
    tools, restricted = boundary("只招女生，不允许访客")
    safe = room(title="Beta House", description="男女不限，无屋主同住", price=Decimal(1300))
    tools.search_result.listings += (safe,)
    tools.observed_listing_ids.add(safe.listing_id)
    plan = current_plan(tools)
    assert plan.action == "compare_eligible" and plan.question is None
    assert plan.eligible_ids == (str(safe.listing_id),)
    assert str(restricted.listing_id) not in plan.eligible_ids
    assert progressive_answer(tools) is None


def test_one_material_question_is_not_repeated_and_does_not_mutate_preferences():
    tools, _ = boundary("只招女生，不允许访客，与屋主同住")
    before = tools.state.model_dump()
    first = current_plan(tools)
    question = progressive_answer(tools)
    assert question.intent == "ask" and not question.listing_ids
    assert question.reply == first.question.text
    tools.progressive_question_history = (first.question.signature,)
    again = current_plan(tools)
    assert again.question is None or again.question.signature != first.question.signature
    assert tools.state.model_dump() == before


def test_unrelated_budget_update_does_not_repeat_same_gender_question():
    tools, _ = boundary("只招女生")
    first = current_plan(tools)
    assert first.question.topic == "occupant_gender"
    tools.progressive_question_history = (first.question.signature,)
    tools.state = state(("budget.max_monthly_sgd", 1500, "hard", "预算1500"))
    tools.search_identity = state_identity(tools.state)
    second = current_plan(tools)
    assert second.question is None
    assert not second.eligible_ids


@pytest.mark.parametrize("source,prefs,reports", [
    ("只招女生", None, ()),
    ("只招女生", None, ("我是男生",)),
    ("不可煮", state(("cooking.required", True, "hard", "必须做饭")), ()),
])
def test_measured_route_fallback_cannot_override_restriction(source, prefs, reports):
    tools, rows = measured_pool()
    if prefs is not None:
        tools.state = prefs
        tools.search_identity = state_identity(prefs)
    for row in rows:
        row.title, row.description = "Alpha House", source
        row.advisor_evidence = inspect_candidate(title=row.title, description=source,
            listing_type="room", metadata={})
    tools.decision = lambda candidate: decision_evidence(candidate, tools.state, reports=reports)
    assert observed_preview(tools) is None

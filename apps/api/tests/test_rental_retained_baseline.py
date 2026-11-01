"""New-option scope cannot silently discard a compatible nearby baseline."""
import re

import pytest
from test_fresh_detail_progression import fixture
from test_rental_progressive_contract import state

from api.domain.conversation_agent import SearchHomes
from api.domain.preference_identity import state_identity
from api.domain.search import SearchReason
from api.services.rental_progressive_gate import current_plan, progressive_answer


def retained_scope(*, baseline=True, comfort=False, excluded=False, hard_change=False):
    tools, rows, _ = fixture(change="hard" if hard_change else None)
    prefs = [(p.field, p.value, p.strength, p.evidence_text) for p in tools.state.values]
    prefs.append(("destination.school", "NUS", "hard", "NUS"))
    if comfort:
        prefs.append(("priority", "comfort", "soft", "舒适优先"))
    tools.state = state(*prefs)
    tools.search_identity = state_identity(tools.state)
    # History remains tied to the same hard query unless explicitly changed.
    from api.domain.candidate_discovery import discovery_identity
    history_state = tools.state
    if hard_change:
        original = [(p.field, 1500 if p.field.value == "budget.max_monthly_sgd" else p.value,
            p.strength, "预算1500" if p.field.value == "budget.max_monthly_sgd" else p.evidence_text)
            for p in tools.state.values]
        history_state = state(*original)
    tools.discovery_history = (tools.discovery_history[0].model_copy(update={
        "preference_identity": discovery_identity(history_state)}),)
    nearby = rows[0].model_copy(update={"match_reasons": (SearchReason(
        code="DESTINATION_REFERENCE_NEARBY", explanation="Source-linked location reference"),),
        **({"description": "普通房单人1000/月，限女生。"} if excluded else {})})
    tools.user_reports = ("我是男生",) if excluded else ()
    tools.search_result = tools.search_result.model_copy(update={"listings": (nearby, *rows[1:])})
    tools.baseline_listing_ids = (nearby.listing_id,) if baseline else ()
    tools.search_page(SearchHomes(tool="listings.search"))
    return tools, nearby


def test_new_unknown_locality_options_prompt_before_replacing_nearby_baseline():
    tools, nearby = retained_scope()
    plan = current_plan(tools)
    assert plan.action == "ask_user" and plan.question.topic == "proximity_tradeoff"
    assert str(nearby.listing_id) not in plan.question.candidate_ids
    answer = progressive_answer(tools)
    assert answer.intent == "ask" and not answer.listing_ids
    assert "还没有确认同样便利的位置" in answer.reply
    assert not re.search(r"\d+\s*分钟", answer.reply)
    assert tools.search_result.listings[0].listing_id == nearby.listing_id


def test_tradeoff_question_is_not_repeated_with_same_semantic_signature():
    tools, _ = retained_scope()
    first = current_plan(tools)
    tools.progressive_question_history = (first.question.signature,)
    again = current_plan(tools)
    assert again.action == "verify_source" and again.question is None
    answer = progressive_answer(tools)
    assert not answer.listing_ids


@pytest.mark.parametrize("change", ["no_baseline", "comfort", "excluded_baseline", "hard_query"])
def test_baseline_guard_does_not_resurrect_ineligible_or_unscoped_choices(change):
    tools, nearby = retained_scope(baseline=change != "no_baseline", comfort=change == "comfort",
        excluded=change == "excluded_baseline", hard_change=change == "hard_query")
    plan = current_plan(tools)
    assert plan.action == "compare_eligible" and plan.question is None
    if change == "excluded_baseline":
        assert tools.decision(nearby).eligibility != "eligible"
    if change == "hard_query":
        assert tools.fresh_discovery_ids is None

from types import SimpleNamespace
from uuid import uuid4

from api.domain.conversation_agent import (
    AgentStep,
    ConversationContext,
    UpdatePreferences,
)
from api.domain.preferences import PreferenceState
from api.domain.rental_dialogue import rental_dialogue_policy
from api.domain.search import ListingSearchRequest
from api.services.conversation_tools import ConversationTools
from api.services.selection_commutes import selected_comparison_call


def staged():
    t = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message="我是NUS学生想合租，预算1500，通勤30分钟，预算不限", message_id="readiness", allow_commute=True)
    t.execute(UpdatePreferences(tool="preferences.propose", operations=[
        {"f": "destination.school", "v": "NUS", "s": "hard", "q": "我是NUS学生"},
        {"f": "rental_mode", "v": "shared", "s": "hard", "q": "想合租"}]))
    t.search_request = ListingSearchRequest(destination_anchors=("NUS",))
    return t


def test_bare_school_intro_does_not_start_unsolicited_batch(monkeypatch):
    t = staged()
    before = t.state.model_dump(mode="json")
    monkeypatch.setattr("api.services.candidate_pool.comparison_ids", lambda *_: (_ for _ in ()).throw(AssertionError("unsolicited route pool")))
    assert rental_dialogue_policy(t.state).initial_scope_only
    assert selected_comparison_call(AgentStep(action="answer", reply="prepare"), t) is None
    assert t.state.model_dump(mode="json") == before


def test_accepted_budget_or_commute_scope_makes_automatic_work_ready():
    for field, value, quote in [("budget.max_monthly_sgd", 1500, "预算1500"),
                                ("commute.max_minutes", 30, "通勤30分钟")]:
        t = staged()
        t.execute(UpdatePreferences(tool="preferences.propose", operations=[
            {"f": field, "v": value, "s": "hard" if field.startswith("budget.") else "soft", "q": quote}]))
        assert rental_dialogue_policy(t.state).automatic_comparison_ready
        assert not rental_dialogue_policy(t.state).initial_scope_only


def test_flexible_budget_does_not_create_a_numeric_cap_or_intake_loop():
    t = staged()
    t.execute(UpdatePreferences(tool="preferences.propose", acknowledgements=[
        {"f": "budget.max_monthly_sgd", "q": "预算不限", "status": "flexible"}]))
    policy = rental_dialogue_policy(t.state)
    assert policy.automatic_comparison_ready and policy.budget_answered_flexible_or_declined
    assert not policy.budget_known and not policy.initial_scope_only


def test_explicit_observed_comparison_not_blocked_by_missing_budget(monkeypatch):
    from api.domain.preference_identity import state_identity
    t = staged()
    listing = uuid4()
    t.search_result = SimpleNamespace()
    t.search_identity = state_identity(t.state)
    monkeypatch.setattr("api.services.candidate_pool.comparison_ids", lambda *_: (listing,))
    call = selected_comparison_call(AgentStep(action="answer", reply="比较这套", listing_ids=(listing,)), t)
    assert call.listing_ids == (listing,)
    assert not rental_dialogue_policy(t.state).budget_known


def test_clarification_does_not_expand_even_an_explicit_shortlist(monkeypatch):
    t = staged()
    monkeypatch.setattr("api.services.candidate_pool.comparison_ids", lambda *_: (_ for _ in ()).throw(AssertionError("clarification must not prepare pool")))
    assert selected_comparison_call(AgentStep(action="answer", intent="ask", reply="预算多少？", listing_ids=(uuid4(),)), t) is None


def test_explicit_preview_can_prepare_pool_before_budget_decision(monkeypatch):
    from api.domain.preference_identity import state_identity
    t = staged()
    listing = uuid4()
    t.search_result = SimpleNamespace()
    t.search_identity = state_identity(t.state)
    monkeypatch.setattr("api.services.candidate_pool.comparison_ids", lambda *_: (listing,))
    call = selected_comparison_call(AgentStep(action="answer", intent="preview", reply="先看看"), t)
    assert call.listing_ids == (listing,)

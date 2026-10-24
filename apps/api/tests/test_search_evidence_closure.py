from datetime import UTC, datetime
from uuid import uuid4

import pytest

from api.commute.capabilities import route_capabilities
from api.commute.estimates import (
    CommuteEstimateRequest,
    estimate_scenario,
    scenario_disclosure,
)
from api.domain.conversation_agent import ConversationContext
from api.domain.preferences import CommuteRecurringSchedule, PreferenceState
from api.domain.rental_need_changes import RentalNeedChanges
from api.services.conversation_tools import ConversationTools
from api.services.rental_preferences import project_constraints
from api.services.rental_search import search_request_for_preferences


def update(tools, message, **changes):
    tools = ConversationTools(ConversationContext(preferences=tools.state), message=message, message_id=uuid4().hex)
    call = RentalNeedChanges(**changes).to_action(message, prior_state=tools.state)
    tools.execute(call)
    return tools


def test_bedroom_bonus_and_cancellation_do_not_remove_hard_floor():
    t = ConversationTools(ConversationContext(preferences=PreferenceState()), message="至少两房", message_id="one")
    t = update(t, "至少两房", minimum_bedrooms=2, rental_mode="whole_unit")
    t = update(t, "三房是加分项，两房仍是底线", preferred_bedrooms=3)
    query = search_request_for_preferences(t.state)
    floors = [(c.target, c.kind.value) for c in query.criteria if c.type == "minimum_bedroom_count"]
    assert floors == [(2, "HARD"), (3, "SOFT")]
    cards = project_constraints(t.state)
    assert any(c["label"] == "加分卧室数" and c["numericValue"] == 3 for c in cards)
    t = update(t, "取消三房加分，两房底线保留", clear_fields=("preferred_bedrooms",))
    assert [(c.target, c.kind.value) for c in search_request_for_preferences(t.state).criteria if c.type == "minimum_bedroom_count"] == [(2, "HARD")]


def test_recurring_arrival_is_explicitly_unsupported_without_inventory_or_destination():
    t = ConversationTools(ConversationContext(preferences=PreferenceState()), message="工作日08:15必须到达", message_id="time")
    t = update(t, t.message, commute_time_semantics="arrive_by", commute_recurring_schedule={"weekdays": [1,2,3,4,5], "local_time": "08:15"})
    values = {v.field.value: v.value for v in t.state.values}
    assert values["commute.recurring_schedule"]["local_time"] == "08:15"
    assert "commute.time_window" not in values
    capability = route_capabilities(t.state)
    assert capability["unsupported_reason"] == "ROUTE.ARRIVAL_TIME_UNSUPPORTED"
    request = CommuteEstimateRequest(task_id=uuid4(), preference_revision=1, client_request_id=uuid4())
    assert estimate_scenario(t.state, request, uuid4(), now=datetime.now(UTC)) is None
    assert "08:15" in next(c["value"] for c in project_constraints(t.state) if c["label"] == "固定通勤时刻")
    t = update(t, "改成每周一三07:10出发", commute_time_semantics="depart_at", commute_recurring_schedule={"weekdays": [1,3], "local_time": "07:10"})
    scenario = estimate_scenario(t.state, request, uuid4(), now=datetime(2026,10,24,10,tzinfo=UTC))
    assert scenario.travel_at.isoformat() == "2026-10-26T07:10:00+08:00"
    assert "08:30" not in scenario_disclosure(t.state, scenario)
    assert "样本日" in scenario_disclosure(t.state, scenario)


@pytest.mark.parametrize("schedule", [
    {"weekdays": [], "local_time": "08:15"},
    {"weekdays": [1,1], "local_time": "08:15"},
    {"weekdays": [True], "local_time": "08:15"},
    {"weekdays": [8], "local_time": "08:15"},
    {"weekdays": [1], "local_time": "24:15"},
])
def test_recurring_schedule_rejects_invalid_days_and_clock(schedule):
    with pytest.raises(ValueError):
        CommuteRecurringSchedule.model_validate(schedule)


def test_release_time_budget_is_explicit_bounded_and_does_not_change_default():
    from types import SimpleNamespace

    from api.llm.releases import conversation_time_budget_ms
    defaults = {"default_ms": 30000, "lease_seconds": 45}
    assert conversation_time_budget_ms(SimpleNamespace(managed=False, policy={"conversation_time_budget_ms": 40000}), **defaults) == 30000
    assert conversation_time_budget_ms(SimpleNamespace(managed=True, policy={}), **defaults) == 30000
    assert conversation_time_budget_ms(SimpleNamespace(managed=True, policy={"conversation_time_budget_ms": 40000}), **defaults) == 40000
    for value in (True, 40001, 0, "40000"):
        with pytest.raises(ValueError):
            conversation_time_budget_ms(SimpleNamespace(managed=True, policy={"conversation_time_budget_ms": value}), **defaults)

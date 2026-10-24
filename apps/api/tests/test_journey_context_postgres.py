"""Committed temporary trip recovery/replay/reset never edits rental conditions."""

from dataclasses import replace

import pytest
from rental_chat_test_support import USER_ID
from test_conversation_agent_postgres import agent, post, postgres_engine

from api.domain.journeys import JourneyState
from api.routes import rental_chat
from api.services.conversation_context import load_conversation_context
from api.services.rental_preferences import RentalPreferenceNotFoundError

__all__ = ["agent", "postgres_engine"]


def test_committed_trip_reuses_origin_and_reset_invalidates_it_without_deleting_history(
    agent, monkeypatch
):
    import api.services.journeys as module

    seen = []

    def plan(session, **kw):
        seen.append(kw["journey"])
        return {
            "status": "needs_resolution",
            "journey_input": kw["journey"].model_dump(mode="json"),
            "message": "地点待确认",
        }

    monkeypatch.setattr(module, "plan_journey", plan)
    old = rental_chat.resolve_agent_release_plan

    def release(*a, **k):
        result = old(*a, **k)
        return replace(
            result,
            served=replace(
                result.served,
                policy={
                    **result.served.policy,
                    "conversation_route_tool_enabled": True,
                    "conversation_review_mode": "on_rejection",
                },
            ),
        )

    monkeypatch.setattr(rental_chat, "resolve_agent_release_plan", release)
    agent.actions.extend(
        [
            {
                "action": "tools",
                "calls": [
                    {
                        "tool": "journey.plan",
                        "origin": "570408",
                        "destination": "Jurong East",
                    }
                ],
            },
            {"action": "answer", "reply": "临时行程起终点已保留。"},
        ]
    )
    r = post(agent, "我住570408，去Jurong East")
    assert r.status_code == 200, r.text
    assert r.json()["preference_state"]["values"] == []
    with agent.factory() as s:
        c = load_conversation_context(s, user_id=USER_ID, task_id=agent.task)
        assert (
            isinstance(c.journey, JourneyState) and c.journey.origin.query == "570408"
        )
    agent.actions.extend(
        [
            {
                "action": "tools",
                "calls": [{"tool": "journey.plan", "destination": "牛车水"}],
            },
            {"action": "answer", "reply": "保持原起点，改查牛车水。"},
        ]
    )
    r = post(agent, "终点改成牛车水", revision=1, message_id="trip-change")
    assert r.status_code == 200, r.text
    assert seen[-1].origin.query == "570408" and seen[-1].destination.query == "牛车水"
    assert not r.json()["preference_state"]["values"]
    before = len(agent.calls)
    replay = post(agent, "终点改成牛车水", revision=1, message_id="trip-change")
    assert replay.json()["replayed"] and len(agent.calls) == before
    agent.actions.extend(
        [
            {
                "action": "tools",
                "calls": [
                    {
                        "tool": "preferences.propose",
                        "reset_search": True,
                        "reset_quote": "重新开始找房",
                    }
                ],
            },
            {"action": "answer", "reply": "好的，开始新的找房讨论。"},
        ]
    )
    r = post(agent, "重新开始找房", revision=2)
    assert r.status_code == 200, r.text
    with agent.factory() as s:
        c = load_conversation_context(s, user_id=USER_ID, task_id=agent.task)
        assert c.journey is None
        with pytest.raises(RentalPreferenceNotFoundError):
            load_conversation_context(s, user_id="foreign", task_id=agent.task)

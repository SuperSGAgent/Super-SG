import json
import os
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import agent, post, postgres_engine  # noqa: F401
from test_rental_advice_delivery import preference
from test_rental_decision_rationale import tools_for_priority

from api.domain.conversation_agent import SearchHomes
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceField, PreferenceStrength
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.search import ListingSearchRequest
from api.persistence.models import RentalPreferenceTurn, RentalWorkflowEvent, UserTask
from api.routes import rental_chat
from api.services import conversation_commutes
from api.services.conversation_tools import ConversationTools


def test_exact_gold_C21_actual_leased_delivery(agent, monkeypatch):  # noqa: F811
    prior, row, _ = tools_for_priority()
    vals = (
        *prior.state.values,
        preference(PreferenceField.COMMUTE_MAX_MINUTES, 35).model_copy(
            update={"strength": PreferenceStrength.SOFT}
        ),
    )
    prior.state = prior.state.model_copy(update={"values": vals})
    prior.original = prior.state
    prior.search_identity = state_identity(prior.state)
    text = "两个人住1200一个月，单人价格请询问。"
    other = row.model_copy(
        update={
            "listing_id": uuid4(),
            "observation_id": uuid4(),
            "address": "Bedok",
            "description": text,
            "monthly_rent_sgd": Decimal(1200),
            "advisor_evidence": inspect_candidate(
                title=row.title, description=text, listing_type="room", metadata={}
            ),
        }
    )
    rows = (row, other)
    resolver = rental_chat.resolve_agent_release_plan

    def resolve(*args, **kwargs):
        plan = resolver(*args, **kwargs)
        return replace(
            plan,
            served=replace(
                plan.served,
                policy={
                    **plan.served.policy,
                    "conversation_route_tool_enabled": True,
                    "conversation_review_mode": "on_rejection",
                    "max_tool_calls_per_turn": 3,
                },
            ),
        )

    monkeypatch.setattr(rental_chat, "resolve_agent_release_plan", resolve)
    with agent.factory.begin() as session:
        session.get(UserTask, agent.task).preference_state = prior.state.model_dump(
            mode="json"
        )
    execute = ConversationTools.execute

    def search(self, call, **kwargs):
        if isinstance(call, SearchHomes):
            from api.services.search import _projection_metadata

            self.search_request = ListingSearchRequest(destination_anchors=("NUS",))
            self.search_locality = SimpleNamespace(
                reference_address="NUS University Hall"
            )
            self.search_result = inventory(*rows).model_copy(
                update={"projection": _projection_metadata(kwargs["session"])}
            )
            self.search_identity = state_identity(self.state)
            self.observed_listing_ids.update(r.listing_id for r in rows)
            return {
                "status": "succeeded",
                "catalog_revision": self.search_result.projection.catalog_revision,
                "listings": [self.card(r, detail=True) for r in rows],
            }
        return execute(self, call, **kwargs)

    monkeypatch.setattr(ConversationTools, "execute", search)
    attempts = []

    def measured(*args, **kwargs):
        key = kwargs["listing_id"]
        attempts.append(str(key))
        item = next(r for r in rows if r.listing_id == key)
        child = deepcopy(prior.observations["route"])
        child.pop("tool")
        child["listing"] = {
            "listing_id": str(key),
            "observation_id": str(item.observation_id),
        }
        child["preference_identity"] = state_identity(kwargs["validated_state"])
        child["binding"].update(
            task_id=str(agent.task),
            catalog_revision=kwargs["catalog_fence"],
            listing_id=str(key),
            observation_id=str(item.observation_id),
            preference_revision=kwargs["preference_revision"],
        )
        child["route"]["itineraries"][0]["total_seconds"] = (
            31 if item == row else 54
        ) * 60
        return child

    monkeypatch.setattr(conversation_commutes, "check_candidate_commute", measured)
    message = "35分钟偏好不变，继续比较；如果资料不足，就直接告诉我差在哪。"
    agent.actions.append({"action": "tools", "calls": [{"tool": "listings.search"}]})
    agent.actions.append(
        {
            "action": "answer",
            "intent": "preview",
            "reply": "先保留旧选项。",
            "listing_ids": [str(row.listing_id)],
        }
    )
    mid = uuid4().hex
    response = post(agent, message, message_id=mid, revision=prior.state.revision)
    body = response.json()
    with agent.factory() as session:
        events = [
            {"type": e.event_type, "payload": e.payload}
            for e in session.scalars(
                select(RentalWorkflowEvent).where(
                    RentalWorkflowEvent.run_id == body["workflow_run_id"]
                )
            )
        ]
    old_calls = len(agent.calls)
    old_attempts = list(attempts)
    replay = post(agent, message, message_id=mid, revision=prior.state.revision)
    artifact = {
        "case": "C21",
        "status": response.status_code,
        "message": message,
        "body": body,
        "events": events,
        "attempts": attempts,
        "replay": replay.json(),
    }
    if proof_path := os.getenv("RENTAL_MODIFIER_PROOF_PATH"):
        f = Path(proof_path)
        assert not f.exists()
        f.write_text(json.dumps(artifact, ensure_ascii=False, indent=2))
        f.chmod(0o600)
    assert response.status_code == 200
    assert body["conversation_agent"]["final_answer_valid"]
    assert "Bedok" in body["reply"] and "其他入住人数" in body["reply"], body["reply"]
    assert "54分钟" in body["reply"] and "软偏好" in body["reply"]
    assert "不是适合你的房源推荐" in body["reply"]
    assert body["advisor"]["candidate_ids"] == [str(row.listing_id)]
    assert attempts == [str(r.listing_id) for r in rows]
    assert (
        body["conversation_agent"]["tool_calls"] <= 3
        and body["conversation_agent"]["model_calls"] <= 3
    )
    assert {v["field"]: v for v in body["preference_state"]["values"]} == {
        v["field"]: v for v in prior.state.model_dump(mode="json")["values"]
    }
    outcome = next(
        e for e in events if e["type"] == "agent.continued_comparison_outcome"
    )["payload"]
    assert outcome["concrete_current_comparison_delivered"]
    assert outcome["alternative_source_ids"] == [str(other.listing_id)]
    with agent.factory() as session:
        assert (
            session.get(UserTask, agent.task).preference_state
            == body["preference_state"]
        )
        turn = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.task_id == agent.task,
            RentalPreferenceTurn.client_message_id == mid,
        ))
        assert turn.preference_state == body["preference_state"]
    assert replay.json()["replayed"] and replay.json()["reply"] == body["reply"]
    assert len(agent.calls) == old_calls and attempts == old_attempts

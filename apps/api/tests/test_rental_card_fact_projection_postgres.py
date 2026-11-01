"""Owned HTTP delivery/snapshot/readback/replay; mocked inventory and model."""

from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import (
    agent,  # noqa: F401
    post,
    postgres_engine,  # noqa: F401
    repair_only_review,
)
from test_listing_claims import listing
from test_rental_card_fact_projection import unproven_visitor_condition

from api.domain.rental_candidate_evidence import inspect_candidate
from api.persistence.models import RentalRecommendationSnapshot
from api.services import conversation_tools
from api.services.recommendations import RecommendationService


@pytest.mark.parametrize("fault", ["bad_quote_span", "bad_reference", "missing_source"])
def test_unproven_same_observation_condition_is_source_first_through_owned_replay(
    agent,  # noqa: F811
    monkeypatch,
    fault,
):
    repair_only_review(monkeypatch)
    row = listing(field="policy.visitors", value=None, status="UNKNOWN").model_copy(
        update={"description": "普通房。"}
    )
    decision = before = None

    def source_inventory(session, request, **kwargs):
        from api.services.search import _projection_metadata

        return inventory(row).model_copy(
            update={"projection": _projection_metadata(session)}
        )

    def stored_shaped_decision(self, candidate):
        nonlocal decision, before
        assert candidate.listing_id == row.listing_id
        assert candidate.observation_id == row.observation_id
        if decision is None:
            decision = unproven_visitor_condition(row, fault, state=self.state,
                owner_id=str(self.user_id), task_id=str(self.task_id),
                catalog_revision=self.search_result.projection.catalog_revision,
                context_epoch=str(self.context_epoch_start_turn))
            before = decision.model_dump_json()
        return decision

    monkeypatch.setattr(conversation_tools, "search_listings", source_inventory)
    monkeypatch.setattr(
        conversation_tools.ConversationTools, "decision", stored_shaped_decision
    )
    agent.actions.extend(
        [
            {"action": "tools", "calls": [{"tool": "listings.search"}]},
            {
                "action": "answer",
                "intent": "preview",
                "reply": "仅展示广告原文，不表示符合入住条件。",
                "listing_ids": [str(row.listing_id)],
                "citations": ["source-1"],
            },
        ]
    )
    mid = uuid4().hex
    message = "先看现有广告例子，不当作适合我的推荐。"
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation_agent"]["final_answer_valid"]
    card = body["recommendation"]["preview"][0]
    texts = (*card["unknowns"], card["next_verification"])
    assert not any(
        "已有说明" in text or "尚需你确认" in text or "实际入住者信息" in text
        for text in texts
    )
    assert (
        "广告原文" in card["next_verification"] or "来源" in card["next_verification"]
    )
    assert card["satisfied"] == [] and card["why_suitable"] is None
    assert any("当前是否仍可租" in text for text in card["unknowns"])
    with agent.factory() as session:
        snapshot = session.scalar(
            select(RentalRecommendationSnapshot).where(
                RentalRecommendationSnapshot.task_id == agent.task
            )
        )
        assert snapshot.response_payload["preview"][0] == card
        restored = RecommendationService(session).current(
            user_id=USER_ID, task_id=agent.task
        )
    assert restored.preview[0].model_dump(mode="json") == card
    calls = len(agent.calls)
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()["replayed"]
    assert (
        replay.json()["recommendation"] == body["recommendation"]
        and len(agent.calls) == calls
    )
    assert decision.model_dump_json() == before


def test_source_only_card_facts_survive_owned_delivery_snapshot_and_replay(
    agent,  # noqa: F811
    monkeypatch,
):
    repair_only_review(monkeypatch)
    original = "普通房，谢绝访客。  无屋主同住  。 可以做饭 。 租期12或24个月  。"
    row = listing(field="cooking_allowed", value=None, status="UNKNOWN").model_copy(
        update={
            "title": "Source Terms House",
            "description": original,
            "advisor_evidence": inspect_candidate(
                title="Source Terms House",
                description=original,
                listing_type="room",
                metadata={"source_details": {"tags": ["  可煮  "]}},
            ),
        }
    )

    def source_inventory(session, request, **kwargs):
        from api.services.search import _projection_metadata

        return inventory(row).model_copy(
            update={"projection": _projection_metadata(session)}
        )

    monkeypatch.setattr(conversation_tools, "search_listings", source_inventory)
    agent.actions.extend(
        [
            {"action": "tools", "calls": [{"tool": "listings.search"}]},
            {
                "action": "answer",
                "intent": "preview",
                "reply": "只看原始广告例子，不代表符合需求。",
                "listing_ids": [str(row.listing_id)],
                "citations": ["source-1"],
            },
        ]
    )
    mid = uuid4().hex
    message = "先看现有广告例子，不当作适合我的推荐。"
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation_agent"]["final_answer_valid"]
    with agent.factory() as session:
        snapshot = session.scalar(
            select(RentalRecommendationSnapshot).where(
                RentalRecommendationSnapshot.task_id == agent.task
            )
        )
        assert snapshot is not None
        stored = snapshot.response_payload["preview"][0]
        restored = RecommendationService(session).current(
            user_id=USER_ID, task_id=agent.task
        )
    assert restored.preview[0].model_dump(mode="json") == stored
    assert stored["satisfied"] == [] and stored["why_suitable"] is None
    facts = "\n".join(stored["unknowns"])
    assert all(
        term in facts for term in ("谢绝访客", "无屋主", "可以做饭", "12或24个月")
    )
    assert "做饭政策尚无" not in facts
    assert "当前是否仍可租" in facts
    assert "仅按明确要求" in facts
    assert "  可煮  " in facts
    assert " 租期12或24个月  " in facts
    calls = len(agent.calls)
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()["replayed"]
    assert replay.json()["recommendation"] == body["recommendation"]
    assert len(agent.calls) == calls


def test_personal_card_canonical_policy_beats_stale_criteria_in_owned_snapshot(
    agent,  # noqa: F811
    monkeypatch,
):
    from api.domain.candidate_evaluation import CandidateEvaluation
    from api.domain.preferences import PreferenceState, PreferenceValue
    from api.persistence.models import UserTask

    repair_only_review(monkeypatch)
    state = PreferenceState(
        revision=1,
        values=tuple(
            PreferenceValue(
                field=field,
                value=value,
                strength="hard",
                source_message_id="seed-user",
                evidence_text=quote,
            )
            for field, value, quote in (
                ("cooking.required", True, "必须能正常做晚饭"),
                ("landlord_resident.accepted", False, "不接受屋主同住"),
                ("policy.visitors", "none", "不带访客"),
                ("budget.max_monthly_sgd", 1500, "预算最多1500"),
                ("household.occupants", 1, "一个人入住"),
            )
        ),
    )
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = state.model_dump(mode="json")
        task.preference_revision = 1
    original = "普通房，单人月租900新币。谢绝访客。无屋主同住。可以做饭。最短租期1年。"
    row = listing(field="cooking_allowed", value=None, status="UNKNOWN").model_copy(
        update={
            "title": "Personal Source Terms",
            "description": original,
            "advisor_group": "primary",
        }
    )
    row = row.model_copy(
        update={
            "advisor_evaluation": CandidateEvaluation(
                listing_id=row.listing_id,
                preference_revision=1,
                catalog_revision="test",
                group="needs_verification",
                criteria=(
                    {
                        "criterion": "cooking.required",
                        "result": "unknown",
                        "severity": "hard",
                        "importance": "primary",
                        "reason_code": "MISSING",
                        "freshness": "unknown",
                    },
                ),
            )
        }
    )

    def personal_inventory(session, request, **kwargs):
        from api.services.search import _projection_metadata

        return inventory(row).model_copy(
            update={"projection": _projection_metadata(session)}
        )

    monkeypatch.setattr(conversation_tools, "search_listings", personal_inventory)
    agent.actions.extend(
        [
            {"action": "tools", "calls": [{"tool": "listings.search"}]},
            {
                "action": "answer",
                "intent": "recommend",
                "reply": "这套广告记录可以做饭、无屋主同住并谢绝访客；当前可租状态仍待核实。",
                "listing_ids": [str(row.listing_id)],
                "citations": ["source-1"],
            },
        ]
    )
    mid = uuid4().hex
    message = "请按我已确认的入住条件检查现有房源。"
    response = post(agent, message, revision=1, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation_agent"]["final_answer_valid"]
    experience = body["recommendation"]
    assert experience is not None, body
    cards = [
        card
        for section in (
            "confirmed_matches",
            "needs_confirmation",
            "alternatives",
            "preview",
        )
        for card in experience[section]
    ]
    assert len(cards) == 1, body
    card = cards[0]
    assert all(
        any(term in fact for fact in card["satisfied"])
        for term in ("谢绝访客", "无屋主", "可以做饭", "最短租期1年")
    )
    assert not any("仅按明确要求" in fact for fact in card["unknowns"])
    assert not any(
        "做饭政策尚无" in fact or "屋主同住条件尚无" in fact or "访客要求尚无" in fact
        for fact in card["unknowns"]
    )
    assert "当前可租状态" in card["next_verification"]
    assert "现有资料尚无可验证依据" not in card["next_verification"]
    with agent.factory() as session:
        restored = RecommendationService(session).current(
            user_id=USER_ID, task_id=agent.task
        )
        restored_cards = (
            *restored.confirmed_matches,
            *restored.needs_confirmation,
            *restored.alternatives,
            *restored.preview,
        )
    assert restored_cards[0].model_dump(mode="json") == card
    calls = len(agent.calls)
    replay = post(agent, message, revision=1, message_id=mid)
    assert replay.status_code == 200 and replay.json()["replayed"]
    assert replay.json()["recommendation"] == experience and len(agent.calls) == calls

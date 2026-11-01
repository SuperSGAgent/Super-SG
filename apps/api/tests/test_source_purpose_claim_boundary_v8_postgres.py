"""Actual ASGI HTTP -> PostgreSQL snapshot/current/replay, external I/O mocked."""

import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import (
    agent as existing_agent,
)
from test_conversation_agent_postgres import (
    post,
    postgres_engine,  # noqa: F401
    repair_only_review,
)
from test_source_purpose_claim_boundary_v8 import advert

from api.config import settings
from api.domain.preferences import PreferenceState, PreferenceValue
from api.persistence.models import (
    RentalRecommendationSnapshot,
    RentalWorkflowToolRun,
    UserTask,
)
from api.services import conversation_tools
from api.services.recommendations import RecommendationService


@pytest.fixture
def agent(postgres_engine, monkeypatch):  # noqa: F811
    # Shared fixture historically raises local model/time budgets. These tests
    # preserve current limits even in-memory; auth/runtime remain mocked.
    limits = {name: getattr(settings, name) for name in (
        "RENTAL_AGENT_MAX_MODEL_CALLS", "WORKFLOW_TIME_BUDGET_MS",
    )}

    def scoped_setattr(obj, name, value):
        if obj is settings and name in limits:
            return
        monkeypatch.setattr(obj, name, value)

    client = existing_agent.__wrapped__(
        postgres_engine, SimpleNamespace(setattr=scoped_setattr),
    )
    client.original_limits = limits
    return client


def setup(agent, monkeypatch, row, *, hidden=None):
    repair_only_review(monkeypatch)
    state = PreferenceState(revision=1, values=tuple(
        PreferenceValue(field=field, value=value, strength="hard",
                        source_message_id="seed-owned-user", evidence_text=quote)
        for field, value, quote in (
            ("budget.max_monthly_sgd", 1479, "最多1479"),
            ("household.occupants", 1, "一个人住"),
            ("cooking.required", True, "需要小煮"),
        )
    ))
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = state.model_dump(mode="json")
        task.preference_revision = 1

    def source_inventory(session, request, **kwargs):
        from api.services.search import _projection_metadata

        return inventory(*((row, hidden) if hidden is not None else (row,))).model_copy(update={
            "projection": _projection_metadata(session),
        })

    monkeypatch.setattr(conversation_tools, "search_listings", source_inventory)
    if directory := os.getenv("V8_SOURCE_PURPOSE_EVIDENCE_DIR"):
        from api.services import conversation_agent

        for name in ("validate_answer", "bind_execution_evidence"):
            original = getattr(conversation_agent, name)

            def instrument(*args, _original=original, _name=name, **kwargs):
                try:
                    return _original(*args, **kwargs)
                except (ValueError, TypeError) as error:
                    path = Path(directory) / "actual-validation-errors.private.jsonl"
                    with path.open("a") as stream:
                        stream.write(json.dumps({"function": _name,
                            "error": str(error), "answer": args[0].model_dump(mode="json")},
                            ensure_ascii=False) + "\n")
                    path.chmod(0o600)
                    raise

            monkeypatch.setattr(conversation_agent, name, instrument)
    return state


def assert_storage_and_replay(agent, body, message, mid, *, case, base_revision=1):
    for card in body["recommendation"]["preview"]:
        for diagnostic in card["tradeoffs"]:
            assert diagnostic not in card["unknowns"]
            assert diagnostic != card["next_verification"]
            assert sum(text == diagnostic for text in (
                *card["satisfied"], *card["tradeoffs"], *card["unknowns"],
                card["next_verification"],
            )) == 1
    with agent.factory() as session:
        snapshot = session.scalar(select(RentalRecommendationSnapshot).where(
            RentalRecommendationSnapshot.task_id == agent.task,
            RentalRecommendationSnapshot.workflow_run_id == body["workflow_run_id"],
        ))
        assert snapshot is not None
        assert snapshot.response_payload == body["recommendation"]
        current = RecommendationService(session).current(
            user_id=USER_ID, task_id=agent.task,
        )
        current_payload = current.json_payload()
        # current() deliberately recomputes catalog freshness, not card facts.
        assert current_payload["binding"]["context_current"] is True
        comparable = current_payload | {"binding": current_payload["binding"] | {
            "context_current": body["recommendation"]["binding"]["context_current"],
        }}
        assert comparable == body["recommendation"]
        ledger = [{"name": tool.tool_name, "parameters": tool.parameters,
                   "status": tool.status, "result": tool.result}
                  for tool in session.scalars(select(RentalWorkflowToolRun).where(
                      RentalWorkflowToolRun.run_id == body["workflow_run_id"],
                  ))]
    calls = len(agent.calls)
    response = post(agent, message, revision=base_revision, message_id=mid)
    assert response.status_code == 200 and response.json()["replayed"]
    assert response.json()["recommendation"] == body["recommendation"]
    assert len(agent.calls) == calls
    assert all(getattr(settings, name) == value
               for name, value in agent.original_limits.items())
    if directory := os.getenv("V8_SOURCE_PURPOSE_EVIDENCE_DIR"):
        path = Path(directory) / f"{case}.private.json"
        assert not path.exists()
        path.write_text(json.dumps({
            "message": message, "client_message_id": mid,
            "response": body, "persisted_snapshot": snapshot.response_payload,
            "current_readback": current_payload,
            "replay_response": response.json(), "actual_tool_ledger": ledger,
            "model_calls_before_replay": calls,
            "model_calls_after_replay": len(agent.calls),
            "unchanged_runtime_limits": agent.original_limits,
        }, ensure_ascii=False, indent=2))
        path.chmod(0o600)


@pytest.mark.parametrize("case", ["double_quote", "body_tag_conflict"])
def test_owned_source_purpose_all_slots_nested_snapshot_current_replay(
    agent, monkeypatch, case,
):
    text = ("两个人住1200一个月，可以炒菜做饭，没有房东。"
            if case == "double_quote" else
            "单人月租1200，不可以煮（杯面OK）。冷气晚上开8小时。")
    row = advert(text, tags=() if case == "double_quote" else ("可煮",))
    before = row.model_dump_json()
    hidden = advert("另一个从未展示的广告，单人月租900，可煮。")
    state = setup(agent, monkeypatch, row, hidden=hidden)
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "listings.search"}]},
        {"action": "answer", "intent": "preview",
         "reply": "以下仅核对原始广告例子，不作适合推荐。",
         "listing_ids": [str(row.listing_id)], "citations": ["source-1"]},
    ])
    message = "先看现有广告例子，不当作适合我的推荐。"
    mid = uuid4().hex
    response = post(agent, message, revision=1, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation_agent"]["final_answer_valid"], body
    assert {item["field"]: item for item in body["preference_state"]["values"]} == {
        item["field"]: item for item in state.model_dump(mode="json")["values"]
    }
    experience = body["recommendation"]
    assert len(experience["preview"]) == 1
    card = experience["preview"][0]
    assert card["satisfied"] == [] and card["why_suitable"] is None
    fulltext = "\n".join((*card["satisfied"], *card["tradeoffs"],
                           *card["unknowns"], card["next_verification"]))
    assert "与比较条件相符" not in fulltext
    assert "与当前入住要求冲突" not in fulltext
    assert "尚需你确认" not in fulltext
    assert card["route_evidence_id"] is None
    for item in (card["listing"], experience["search_result"]["listings"][0]):
        assert item["description"] == text
        assert item["screening"]["decisions"] == []
        assert item["screening"]["overall_hard_outcome"] == "UNKNOWN"
        assert item["match_reasons"] == [] and item["ranking_components"] == []
        assert item["advisor_evaluation"] is None
        if case == "double_quote":
            assert item["monthly_rent_sgd"] is None
        else:
            assert item["cooking_allowed"] is None
    if case == "double_quote":
        assert "两个人住1200一个月" in fulltext
    else:
        assert "来源表述冲突" in fulltext
        assert "正文" in fulltext and "来源标签" in fulltext
        assert "description" not in fulltext and "tags.0" not in fulltext
        assert "不可以煮" in fulltext and "可煮" in fulltext
        assert "8小时" in fulltext
        assert len(card["tradeoffs"]) == 1
        diagnostic = card["tradeoffs"][0]
        assert diagnostic not in card["unknowns"]
        assert diagnostic != card["next_verification"]
        assert "不可以煮" not in card["next_verification"]
        assert "可煮" not in card["next_verification"]
        assert sum(text == diagnostic for text in (
            *card["satisfied"], *card["tradeoffs"], *card["unknowns"],
            card["next_verification"],
        )) == 1
    assert_storage_and_replay(agent, body, message, mid, case=case)
    assert row.model_dump_json() == before

    # A later original-source request may reread exactly this actually served
    # source, not search again or discover another observation.
    agent.actions.append({
        "action": "answer", "intent": "preview",
        "reply": "以下核对已展示的广告原文，不作适合推荐：" + text,
        "listing_ids": [str(row.listing_id)], "citations": ["source-1"],
    })
    original_message = "暂停，只核对第一套广告原文，不查新房和路线。"
    original_mid = uuid4().hex
    original = post(agent, original_message, revision=body["preference_revision"],
                    message_id=original_mid)
    assert original.status_code == 200, original.text
    original_body = original.json()
    if directory := os.getenv("V8_SOURCE_PURPOSE_EVIDENCE_DIR"):
        debug = Path(directory) / f"{case}-original-response.private.json"
        debug.write_text(json.dumps(original_body, ensure_ascii=False, indent=2))
        debug.chmod(0o600)
    assert original_body["conversation_agent"]["final_answer_valid"], json.dumps(
        original_body, ensure_ascii=False,
    )
    with agent.factory() as session:
        tools = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == original_body["workflow_run_id"],
        )))
    assert [(tool.tool_name, tool.parameters.get("listing_id")) for tool in tools] == [
        ("listings.detail", str(row.listing_id)),
    ]
    assert all(tool.status == "succeeded" for tool in tools)
    assert_storage_and_replay(
        agent, original_body, original_message, original_mid, case=case + "-original",
        base_revision=body["preference_revision"],
    )


def test_personal_hard_conflict_stays_rejected_in_final_snapshot_and_replay(
    agent, monkeypatch,
):
    row = advert("单人月租1200，不可以煮。")
    setup(agent, monkeypatch, row)
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "listings.search"}]},
        {"action": "answer", "intent": "preview",
         "reply": "这条广告禁止做饭，不能作为符合保存条件的选择。",
         "listing_ids": [], "citations": ["source-1"]},
    ])
    message = "按已保存的一个人入住和需要小煮条件继续筛选，不看不符合条件的广告。"
    mid = uuid4().hex
    response = post(agent, message, revision=1, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation_agent"]["final_answer_valid"], body
    assert not body["advisor"]["candidate_ids"]
    experience = body["recommendation"]
    assert experience is not None
    assert not any(experience[name] for name in (
        "confirmed_matches", "needs_confirmation", "alternatives", "preview",
    ))
    assert not experience["search_result"]["listings"]
    assert_storage_and_replay(agent, body, message, mid, case="personal-hard-conflict")

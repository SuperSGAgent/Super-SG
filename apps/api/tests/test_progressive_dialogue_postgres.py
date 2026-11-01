"""Owned real endpoint and leased tools; synthetic author/inventory only."""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from rental_chat_test_support import AUDIENCE, ISSUER, KEY, USER_ID
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import (
    agent,  # noqa: F401
    post,
    postgres_engine,  # noqa: F401
    repair_only_review,
)
from test_progressive_recommendations import _listing
from test_rental_progressive_contract import state

from api.domain.rental_candidate_evidence import inspect_candidate
from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.persistence.models import (
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowRun,
    UserTask,
)
from api.services import conversation_tools


def setup_restricted(agent, monkeypatch):  # noqa: F811
    repair_only_review(monkeypatch)
    source = "普通房单人1300/月，限女生，无屋主同住，包水电网。"
    row = _listing(eligibility="needs_confirmation", rent=1300).model_copy(update={
        "title": "Alpha House", "description": source,
        "advisor_evidence": inspect_candidate(title="Alpha House", description=source,
            listing_type="room", metadata={})})
    def results(session, request, **kwargs):
        from api.services.search import _projection_metadata
        return inventory(row).model_copy(update={"projection": _projection_metadata(session)})
    monkeypatch.setattr(conversation_tools, "search_listings", results)
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = state(
            ("budget.max_monthly_sgd", 1500, "hard", "预算1500"),
            ("household.occupants", 1, "hard", "一个人住")).model_dump(mode="json")
    return row


def search_action(agent):  # noqa: F811
    agent.actions.append({"action": "tools", "calls": [{"tool": "listings.search"}]})


def ask_first(agent):  # noqa: F811
    search_action(agent)
    response = post(agent, "按已保存的预算和人数继续找房。")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation_agent"]["final_answer_valid"]
    assert not body["advisor"]["candidate_ids"]
    assert "入住" in body["reply"] or "性别" in body["reply"]
    return body


def events(agent, kind, *, run_id=None, client_message_id=None):  # noqa: F811
    with agent.factory() as session:
        query = select(RentalWorkflowEvent.payload).join(
            RentalWorkflowRun, RentalWorkflowRun.id == RentalWorkflowEvent.run_id).join(
            RentalPreferenceTurn, RentalPreferenceTurn.workflow_run_id == RentalWorkflowRun.id).where(
            RentalWorkflowRun.task_id == agent.task, RentalPreferenceTurn.task_id == agent.task,
            RentalWorkflowEvent.event_type == kind)
        if run_id is not None:
            query = query.where(RentalWorkflowRun.id == run_id)
        if client_message_id is not None:
            query = query.where(RentalPreferenceTurn.client_message_id == client_message_id)
        return list(session.scalars(query.order_by(
            RentalPreferenceTurn.sequence, RentalWorkflowEvent.sequence)))


@pytest.mark.parametrize("answer,expected", [("女生", "female"), ("男生", "male"),
    ("不方便回答", None)])
def test_owned_question_bare_response_controls_eligibility_and_replays_once(agent, monkeypatch, answer, expected):  # noqa: F811
    row = setup_restricted(agent, monkeypatch)
    first = ask_first(agent)
    questions = events(agent, "agent.rental_progressive_question")
    assert len(questions) == 1
    search_action(agent)
    if expected == "female":
        agent.actions.append({"action": "answer", "intent": "preview",
            "reply": "Alpha House广告的性别条件与你刚才的回答相符，当前空房仍需核实。",
            "listing_ids": [str(row.listing_id)], "citations": ["source-1"]})
    mid = uuid4().hex
    response = post(agent, answer, revision=first["preference_revision"], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation_agent"]["final_answer_valid"]
    assert body["preference_state"]["values"] == first["preference_state"]["values"]
    if expected == "female":
        assert body["advisor"]["candidate_ids"] == [str(row.listing_id)]
    else:
        assert not body["advisor"]["candidate_ids"]
        assert len(events(agent, "agent.rental_progressive_question")) == 1
    facts = events(agent, "agent.rental_eligibility_answers")
    assert facts and facts[-1]["answers"][-1]["quote"] == answer
    assert facts[-1]["answers"][-1]["value"] == expected
    calls = len(agent.calls)
    assert post(agent, answer, revision=first["preference_revision"], message_id=mid).json()["replayed"]
    assert len(agent.calls) == calls
    assert len(events(agent, "agent.rental_eligibility_answers")) == len(facts)


def test_unowned_bare_response_never_fabricates_occupant_gender(agent, monkeypatch):  # noqa: F811
    setup_restricted(agent, monkeypatch)
    search_action(agent)
    response = post(agent, "女生")
    assert response.status_code == 200, response.text
    body = response.json()
    assert not body["advisor"]["candidate_ids"]
    facts = events(agent, "agent.rental_eligibility_answers")
    assert not any(p.get("answers") for p in facts)


def test_unrelated_budget_update_does_not_repeat_owned_material_question(agent, monkeypatch):  # noqa: F811
    setup_restricted(agent, monkeypatch)
    first = ask_first(agent)
    agent.actions.append({"action": "tools", "calls": [{"tool": "preferences.propose", "operations": [
        {"f": "budget.max_monthly_sgd", "v": 1450,
         "s": "hard", "q": "预算改1450"}]}]})
    search_action(agent)
    agent.actions.append({"action": "answer", "reply": "预算已调整，尚未确认符合入住资格的选择。"})
    response = post(agent, "预算改1450，继续比较。", revision=first["preference_revision"])
    assert response.status_code == 200, response.text
    assert not response.json()["advisor"]["candidate_ids"]
    assert len(events(agent, "agent.rental_progressive_question")) == 1


def test_foreign_account_cannot_adopt_owned_question_answer(agent, monkeypatch):  # noqa: F811
    setup_restricted(agent, monkeypatch)
    first = ask_first(agent)
    foreign = jwt.encode({"sub": USER_ID + "-foreign", "iss": ISSUER, "aud": AUDIENCE,
        "exp": datetime.now(UTC) + timedelta(minutes=5), "permissions": ["listing:search"]},
        KEY, algorithm="HS256")
    before = len(agent.calls)
    response = post(agent, "女生", revision=first["preference_revision"], token=foreign)
    assert response.status_code in {403, 404}
    assert len(agent.calls) == before
    assert not any(p.get("answers") for p in events(agent, "agent.rental_eligibility_answers"))


def qualify_female(agent):  # noqa: F811
    first = ask_first(agent)
    search_action(agent)
    agent.actions.append({"action": "answer", "reply": "已核对广告条件，空房仍待确认。"})
    response = post(agent, "女生", revision=first["preference_revision"])
    assert response.status_code == 200, response.text
    assert events(agent, "agent.rental_eligibility_answers")[-1]["answers"][-1]["value"] == "female"
    return response.json()


def test_actual_occupant_role_change_retires_previous_bound_gender(agent, monkeypatch):  # noqa: F811
    setup_restricted(agent, monkeypatch)
    previous = qualify_female(agent)
    search_action(agent)
    agent.actions.append({"action": "answer", "reply": "实际入住者已更正，未确认符合广告资格。"})
    response = post(agent, "更正，实际入住者换成朋友，不是我本人入住。",
        revision=previous["preference_revision"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert not body["advisor"]["candidate_ids"]
    assert not any(a["topic"] == "occupant_gender" and a["status"] == "answered"
        for a in events(agent, "agent.rental_eligibility_answers")[-1]["answers"])


def test_source_only_inspection_does_not_bind_qualification_or_resume_search(agent, monkeypatch):  # noqa: F811
    row = setup_restricted(agent, monkeypatch)
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "listings.search"}]},
        {"action": "answer", "intent": "preview", "reply": "仅为原始广告例子，不代表适合。",
         "listing_ids": [str(row.listing_id)], "citations": ["source-1"]}])
    first = post(agent, "先给我看现有广告例子，不要当作适合推荐。")
    assert first.status_code == 200, first.text
    agent.actions.append({"action": "answer", "reply": "无法读取广告原文。"})
    response = post(agent, "暂停，只核对第一套广告原文。",
        revision=first.json()["preference_revision"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation_agent"]["final_answer_valid"]
    assert "原文节选" in body["reply"] and "限女生" in body["reply"]
    assert body["conversation_agent"]["tool_calls"] == 1
    assert not events(agent, "agent.rental_progressive_question")
    assert not any(p.get("answers") for p in events(agent, "agent.rental_eligibility_answers"))


@pytest.mark.parametrize("prior", ["female", "declined", "role_change"])
def test_later_model_timeout_preserves_active_answers_without_resurrecting_old_role(agent, monkeypatch, prior):  # noqa: F811
    row = setup_restricted(agent, monkeypatch)
    if prior == "declined":
        first = ask_first(agent)
        search_action(agent)
        response = post(agent, "不方便回答", revision=first["preference_revision"])
        assert response.status_code == 200, response.text
        previous = response.json()
    else:
        previous = qualify_female(agent)
    before = events(agent, "agent.rental_eligibility_answers")[-1]["answers"]
    assert before
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT),
        LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    message = ("更正，实际入住者换成朋友，不是我本人入住。" if prior == "role_change"
        else "插问一下地铁站是什么，不改需求。")
    response = post(agent, message, revision=previous["preference_revision"])
    assert response.status_code == 200, response.text
    timed_out = response.json()
    assert "LLM.TIMEOUT" in timed_out["conversation_agent"]["errors"]
    assert not timed_out["advisor"]["candidate_ids"]
    after = events(agent, "agent.rental_eligibility_answers")[-1]["answers"]
    assert after == ([] if prior == "role_change" else before)
    assert timed_out["preference_state"]["values"] == previous["preference_state"]["values"]
    search_action(agent)
    if prior == "female":
        agent.actions.append({"action": "answer", "intent": "preview",
            "reply": "Alpha House的广告性别条件与你此前回答相符，空房待核实。",
            "listing_ids": [str(row.listing_id)], "citations": ["source-1"]})
    final = post(agent, "继续比较。", revision=timed_out["preference_revision"])
    assert final.status_code == 200, final.text
    if prior == "female":
        assert final.json()["advisor"]["candidate_ids"] == [str(row.listing_id)]
    else:
        assert not final.json()["advisor"]["candidate_ids"]
    assert events(agent, "agent.rental_eligibility_answers")[-1]["answers"] == after


@pytest.mark.parametrize("answer,expected", [("女生", "female"), ("不方便回答", None)])
def test_committed_bare_answer_survives_failed_generation_run(agent, monkeypatch, answer, expected):  # noqa: F811
    row = setup_restricted(agent, monkeypatch)
    first = ask_first(agent)
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT),
        LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    mid = uuid4().hex
    response = post(agent, answer, revision=first["preference_revision"], message_id=mid)
    assert response.status_code == 200, response.text
    failed = response.json()
    assert "LLM.TIMEOUT" in failed["conversation_agent"]["errors"]
    assert "信息已记下" in failed["reply"]
    current_events = events(agent, "agent.rental_eligibility_answers",
        run_id=failed["workflow_run_id"], client_message_id=mid)
    assert len(current_events) == 1
    durable = current_events[0]["answers"]
    assert durable[-1]["quote"] == answer and durable[-1]["value"] == expected
    calls = len(agent.calls)
    count = len(events(agent, "agent.rental_eligibility_answers"))
    replay = post(agent, answer, revision=first["preference_revision"], message_id=mid)
    assert replay.json()["replayed"] and replay.json()["reply"] == failed["reply"]
    assert len(agent.calls) == calls
    assert len(events(agent, "agent.rental_eligibility_answers")) == count
    search_action(agent)
    if expected == "female":
        agent.actions.append({"action": "answer", "intent": "preview",
            "reply": "Alpha House广告的性别要求与你此前回答相符，空房仍需核实。",
            "listing_ids": [str(row.listing_id)], "citations": ["source-1"]})
    following = post(agent, "继续比较。", revision=failed["preference_revision"])
    assert following.status_code == 200, following.text
    assert events(agent, "agent.rental_eligibility_answers",
        run_id=following.json()["workflow_run_id"])[0]["answers"] == durable
    if expected == "female":
        assert following.json()["advisor"]["candidate_ids"] == [str(row.listing_id)]
    else:
        assert not following.json()["advisor"]["candidate_ids"]

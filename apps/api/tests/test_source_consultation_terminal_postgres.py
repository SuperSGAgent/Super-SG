"""Successful owned source inspection completes from receipts, not author retries."""
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import (
    agent,  # noqa: F401
    post,
    postgres_engine,  # noqa: F401
    repair_only_review,
)
from test_progressive_recommendations import _listing

from api.domain.conversation_agent import ReadHome
from api.services import conversation_tools
from api.services.conversation_tools import ConversationTools


def test_owned_source_read_finishes_without_repeated_unavailable_author_claims(agent, monkeypatch):  # noqa: F811
    repair_only_review(monkeypatch)
    row = _listing(eligibility="needs_confirmation", rent=1200).model_copy(update={
        "title": "Alpha House", "description": "小房600/月，普通房单人1200，水电网另计。"})
    def source_inventory(session, request, **kwargs):
        from api.services.search import _projection_metadata
        return inventory(row).model_copy(update={"projection": _projection_metadata(session)})
    monkeypatch.setattr(conversation_tools, "search_listings", source_inventory)
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "listings.search"}]},
        {"action": "answer", "intent": "preview", "reply": "只是原始广告示例，不代表符合需求。",
         "listing_ids": [str(row.listing_id)], "citations": ["source-1"]}])
    first = post(agent, "先看现有广告例子，不当作适合我的推荐。")
    assert first.status_code == 200, first.text
    calls = []
    original_execute = ConversationTools.execute
    def executed(self, call, **kwargs):
        calls.append(call)
        return original_execute(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, "execute", executed)
    # This deliberately misleading initial draft must trigger the same bounded
    # owned detail read. Once succeeded, another author attempt adds no facts.
    agent.actions.append({"action": "answer", "reply": "我无法核对刚才广告原文。"})
    response = post(agent, "暂停，只核对第一套广告的原文报价与入住限制，不要新找房或算路。",
        revision=first.json()["preference_revision"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation_agent"]["final_answer_valid"]
    assert len(calls) == 1 and isinstance(calls[0], ReadHome)
    assert calls[0].listing_id == row.listing_id
    assert body["conversation_agent"]["model_calls"] == 1
    assert body["conversation_agent"]["tool_calls"] == 1
    assert body["advisor"]["candidate_ids"] == [str(row.listing_id)]
    assert "原文节选" in body["reply"] and "1200/月" not in body["reply"]
    assert body["preference_state"]["values"] == first.json()["preference_state"]["values"]


def test_two_requested_owned_source_reads_finish_only_after_both_receipts(agent, monkeypatch):  # noqa: F811
    repair_only_review(monkeypatch)
    row = _listing(eligibility="needs_confirmation", rent=1200).model_copy(update={
        "title": "Alpha House", "description": "小房600/月，普通房单人1200，水电网另计。"})
    second = _listing(eligibility="needs_confirmation", rent=1300).model_copy(update={
        "title": "Beta House", "description": "普通房1300/月，限一人。"})
    def source_inventory(session, request, **kwargs):
        from api.services.search import _projection_metadata
        return inventory(row,second).model_copy(update={"projection": _projection_metadata(session)})
    monkeypatch.setattr(conversation_tools, "search_listings", source_inventory)
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "listings.search"}]},
        {"action": "answer", "intent": "preview", "reply": "只是原始广告示例，不代表符合需求。",
         "listing_ids": [str(row.listing_id),str(second.listing_id)], "citations": ["source-1"]}])
    first = post(agent, "先看现有广告例子，不当作适合我的推荐。")
    assert first.status_code == 200, first.text
    calls = []
    original_execute = ConversationTools.execute
    def executed(self, call, **kwargs):
        calls.append(call)
        return original_execute(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, "execute", executed)
    # This deliberately misleading initial draft must trigger the same bounded
    # owned detail read. Once succeeded, another author attempt adds no facts.
    agent.actions.append({"action": "answer", "reply": "我无法核对刚才广告原文。"})
    response = post(agent, "暂停，只核对第一套和第二套广告的原文报价与入住限制，不要新找房或算路。",
        revision=first.json()["preference_revision"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation_agent"]["final_answer_valid"]
    assert len(calls) == 2 and all(isinstance(call,ReadHome) for call in calls)
    assert {call.listing_id for call in calls} == {row.listing_id,second.listing_id}
    assert body["conversation_agent"]["model_calls"] == 1
    assert body["conversation_agent"]["tool_calls"] == 2
    assert set(body["advisor"]["candidate_ids"]) == {str(row.listing_id),str(second.listing_id)}
    assert "原文节选" in body["reply"] and "1200/月" not in body["reply"]
    assert body["preference_state"]["values"] == first.json()["preference_state"]["values"]

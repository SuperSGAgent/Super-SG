import json
import os
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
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
from api.persistence.models import RentalWorkflowEvent, UserTask
from api.routes import rental_chat
from api.services import conversation_commutes
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize("mode", ["current", "changed_actor", "hash", "span", "owner", "foreign_run", "missing_observation", "missing_event", "old_epoch", "failed_final", "run_list", "run_bool", "run_string", "run_null", "run_agent_list", "run_agent_bool", "run_agent_string", "run_agent_null", "run_advisor_list", "turn_list", "turn_bool", "turn_string", "turn_null", "turn_agent_list", "turn_agent_bool", "turn_agent_string", "turn_agent_null", "turn_advisor_list", "collection_two", "collection_ordinal", "collection_selected", "collection_latest_control", "collection_partial", "collection_budget", "collection_outside_scope", "collection_english", "collection_neg_recipient", "collection_neg_dative", "collection_passive", "collection_contraction", "collection_unknown", "collection_contradictory", "collection_relative_category", "collection_relative_category_proposed"])
def test_validated_pending_source_survives_reload_for_paused_read_only(
    agent, monkeypatch, mode  # noqa: F811
):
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
            "address": "Bedok Pending",
            "title": "Bedok Pending",
            "description": text,
            "monthly_rent_sgd": Decimal(1200),
            "advisor_evidence": inspect_candidate(
                title=row.title, description=text, listing_type="room", metadata={}
            ),
        }
    )
    third = other.model_copy(update={
        'listing_id': uuid4(), 'observation_id': uuid4(),
        'address': 'Tampines Pending', 'title': 'Tampines Pending'})
    rows = (row, other, third) if mode.startswith('collection_') else (row, other)
    resolver = rental_chat.resolve_agent_release_plan
    tool_limit = 3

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
                    "max_tool_calls_per_turn": tool_limit,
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

    assert response.status_code == 200
    assert body["conversation_agent"]["final_answer_valid"]
    assert "Bedok" in body["reply"] and "其他入住人数" in body["reply"], body["reply"]
    assert replay.json()["replayed"] and replay.json()["reply"] == body["reply"]

    from rental_chat_test_support import USER_ID

    from api.domain.conversation_agent import ReadHome
    from api.services import conversation_tools as tools_module
    from api.services.conversation_context import load_conversation_context

    if mode == "changed_actor":
        with agent.factory.begin() as session:
            task = session.get(UserTask, agent.task)
            changed = deepcopy(task.preference_state)
            for value in changed["values"]:
                if value["field"] == "household.occupants":
                    value["value"] = 2
            task.preference_state = changed
    allowed = mode in {"current", "changed_actor"} or mode.startswith('collection_')
    if not allowed:
        from api.persistence.models import RentalPreferenceTurn, RentalWorkflowRun
        from api.services.rental_displayed_sources import EVENT
        with agent.factory.begin() as session:
            event = session.scalar(select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id == body["workflow_run_id"],
                RentalWorkflowEvent.event_type == EVENT))
            proof = deepcopy(event.payload)
            if mode.startswith(('run_', 'turn_')):
                if mode.startswith('run_'):
                    target = session.get(RentalWorkflowRun, body['workflow_run_id'])
                else:
                    target = session.scalar(select(RentalPreferenceTurn).where(
                        RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
                field = mode.split('_', 1)[1]
                values = {'list': [], 'bool': True, 'string': 'not-an-object', 'null': None}
                if field in values:
                    target.response_payload = values[field]
                else:
                    payload = deepcopy(target.response_payload)
                    nested, shape = field.split('_')
                    payload['conversation_agent' if nested == 'agent' else nested] = values[shape]
                    target.response_payload = payload
            if mode == "hash": proof["final_reply_sha256"] = "0" * 64
            elif mode == "span": proof["sources"][0]["start"] += 1
            elif mode == "owner": proof["owner_id"] = "foreign-owner"
            elif mode == "foreign_run": proof["run_id"] = str(uuid4())
            elif mode == "missing_observation": proof["sources"][0].pop("observation_id")
            elif mode == "missing_event": event.event_type = "test.removed_delivery_proof"
            elif mode in {"old_epoch", "failed_final"}:
                turn = session.scalar(select(RentalPreferenceTurn).where(
                    RentalPreferenceTurn.workflow_run_id == body["workflow_run_id"]))
                payload = deepcopy(turn.response_payload)
                if mode == "old_epoch": payload["conversation_agent"]["context_epoch_start_turn"] = turn.sequence + 1
                else: payload["conversation_agent"]["final_answer_valid"] = False
                turn.response_payload = payload
            event.payload = proof
    follow_revision = body['preference_revision']
    if mode == 'collection_latest_control':
        agent.actions.append({'action': 'answer', 'intent': 'ask', 'reply': '找房保持暂停，等待你的下一步指示。'})
        control = post(agent, '先保持暂停，不用查看任何广告。', message_id=uuid4().hex,
            revision=body['preference_revision'])
        assert control.status_code == 200
        follow_revision = control.json()['preference_revision']
    with agent.factory() as session:
        refs = load_conversation_context(
            session, user_id=USER_ID, task_id=agent.task
        ).historical_candidate_refs
    pending_refs = [ref for ref in refs if ref["listing_id"] == str(other.listing_id)]
    assert bool(pending_refs) == allowed
    if allowed: assert pending_refs[0]["previously_selected"] == "false"
    observed = []

    def tracked(self, call, **kwargs):
        observed.append(
            {"tool": call.tool, "listing_id": str(getattr(call, "listing_id", ""))}
        )
        assert isinstance(call, ReadHome), "Only named source detail permitted"
        if mode == 'collection_partial' and call.listing_id == third.listing_id:
            return {'status': 'failed', 'listing_id': str(call.listing_id), 'code': 'DETAIL.READ_FAILED'}
        return execute(self, call, **kwargs)

    def source_inventory(session, request, **kwargs):
        from api.services.search import _projection_metadata

        ids = kwargs.get("only_listing_ids")
        found = tuple(r for r in rows if ids is None or r.listing_id in ids)
        return inventory(*found).model_copy(
            update={"projection": _projection_metadata(session)}
        )

    monkeypatch.setattr(ConversationTools, "execute", tracked)
    monkeypatch.setattr(tools_module, "search_listings", source_inventory)
    agent.actions.append(
        {
            "action": "answer",
            "intent": "advise",
            "reply": "找房保持暂停，只核对你刚刚指定的广告原文。",
        }
    )
    request = (
        "只核对你刚刚提到的Bedok Pending那条广告原文，不找新房，不查路线，保持暂停。"
    )
    expected_ids = [other.listing_id] if allowed else []
    if mode.startswith('collection_'):
        request = '先保持暂停，请把你上一条回答里提及、但没有作为合适选择推荐的房源广告原文分别给我看，重点是报价和入住限制。只读已经提到的来源，不找新房，不查路线。'
        expected_ids = [other.listing_id, third.listing_id]
        if mode == 'collection_neg_recipient':
            request = '保持暂停，请把上一条里提到但没推荐给我的广告原文分别读给我，核对报价和入住限制。只看那些已经提到的，不找新的、不再算路。'
        elif mode in {'collection_relative_category', 'collection_relative_category_proposed'}:
            request = '把前一条里仅作线索、没列为合适推荐的广告原文给我核对一下，各自租金和入住限制都要看；先保持暂停，不新增搜索，也不重算行程。'
        elif mode == 'collection_neg_dative':
            request = '保持暂停，只核对上一条没给我推荐的广告原文。'
        elif mode == 'collection_passive':
            request = '保持暂停，只核对上一条没有被推荐的广告原文。'
        elif mode == 'collection_contraction':
            request = "Show the ads you didn't recommend in your last answer. Keep search paused."
        elif mode in {'collection_unknown', 'collection_contradictory'}:
            qualifier = '可能推荐过的' if mode == 'collection_unknown' else '推荐与没推荐的'
            request = f'保持暂停，只核对上一条{qualifier}广告原文。'
            expected_ids = []
        elif mode == 'collection_english':
            request = 'Show the ads you mentioned but did not recommend in your last answer. Keep search paused.'
        elif mode == 'collection_ordinal':
            request = '保持暂停，只核对上一条未推荐的第一条广告原文，不查新房或路线。'
            expected_ids = [other.listing_id]
        elif mode == 'collection_selected':
            request = '保持暂停，只看上一条推荐的房源原文，不查新房或路线。'
            expected_ids = [row.listing_id]
        elif mode == 'collection_latest_control':
            expected_ids = []
        elif mode == 'collection_budget':
            tool_limit = 1
            expected_ids = [other.listing_id]
    if mode in {'collection_budget', 'collection_outside_scope', 'collection_relative_category_proposed'}:
        agent.actions[-1] = {'action': 'tools', 'calls': [
            {'tool': 'listings.detail', 'listing_id': str(key)} for key in
            ((other.listing_id, third.listing_id) if mode in {'collection_budget', 'collection_relative_category_proposed'} else
             (row.listing_id, other.listing_id, third.listing_id))]}
    before_consumer_model = len(agent.calls)
    nextmid = uuid4().hex
    nextresponse = post(
        agent, request, message_id=nextmid, revision=follow_revision
    )
    nextbody = nextresponse.json()
    if mode.startswith('collection_') and len(agent.calls) > before_consumer_model:
        packet = json.loads(agent.calls[before_consumer_model]['messages'][0]['content'])
        planning = packet['context']['paused_source_consultation']
        planned = [] if mode in {'collection_latest_control', 'collection_unknown', 'collection_contradictory'} else (
            [str(row.listing_id)] if mode == 'collection_selected' else
            [str(other.listing_id)] if mode == 'collection_ordinal' else
            [str(other.listing_id), str(third.listing_id)])
        assert planning['requested_source_ids'] == planned
        assert planning['allowed'] == bool(planned)
    old_calls = len(agent.calls)
    old_observed = list(observed)
    old_attempts = list(attempts)
    nextreplay = post(
        agent, request, message_id=nextmid, revision=follow_revision
    )
    supplemental = {
        "expected_before_execution_gold": "continuation-independent-source-consumer-gold.private.json",
        "prior_C21": body,
        "prior_source_event": events,
        "loaded_historical_refs": refs,
        "actually_executed": observed,
        "next_status": nextresponse.status_code,
        "next_response": nextbody,
        "next_replay": nextreplay.json(),
        "expected_pending_source_id": str(other.listing_id),
    }
    if proof_path := os.getenv("DISPLAYED_SOURCE_PROOF_PATH"):
        sf = Path(proof_path + ("-" + mode) + ".private.json")
        assert not sf.exists()
        sf.write_text(
            json.dumps(
                {"producer": artifact, "consumer": supplemental},
                ensure_ascii=False,
                indent=2,
            )
        )
        sf.chmod(0o600)
    assert nextresponse.status_code == 200
    assert observed == [{'tool': 'listings.detail', 'listing_id': str(key)} for key in expected_ids], nextbody['reply']
    if expected_ids:
        assert "原文" in nextbody["reply"]
        if other.listing_id in expected_ids:
            assert text in nextbody["reply"].replace("\n", "")
    assert nextreplay.json()["replayed"]
    assert (
        len(agent.calls) == old_calls
        and observed == old_observed
        and attempts == old_attempts
    )
    assert nextbody["conversation_agent"]["final_answer_valid"]
    if expected_ids: assert "不作适合推荐" in nextbody["reply"]
    assert "54分钟" not in nextbody["reply"]
    assert nextbody["conversation_agent"]["tool_calls"] == len(expected_ids)
    if mode in {'collection_partial', 'collection_budget'}:
        assert '另有1条已展示广告本轮未读成' in nextbody['reply']
    with agent.factory() as session:
        assert load_conversation_context(
            session, user_id=USER_ID, task_id=agent.task
        ).search_paused

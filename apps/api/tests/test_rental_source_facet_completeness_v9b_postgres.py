"""V9b exact incidental ad quotations through real durable delivery and replay.

Uses the existing native fixture protocol, unchanged production allowances and
mock providers/models. The new ad text deliberately contains unmeasured travel
inside the same complete contradictory cooking clause.
"""
import json
import os
import traceback
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import post, repair_only_review
from test_rental_decision_rationale import tools_for_priority
from test_source_purpose_claim_boundary_v8 import advert
from test_source_purpose_claim_boundary_v8_postgres import (  # noqa: F401
    agent,
    postgres_engine,
)

from api.domain.conversation_agent import ReadHome, SearchHomes
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceValue
from api.domain.search import ListingSearchRequest
from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.persistence.models import (
    RentalPreferenceTurn,
    RentalRecommendationSnapshot,
    RentalWorkflowEvent,
    UserTask,
)
from api.routes import rental_chat
from api.services import conversation_agent as agent_service
from api.services import conversation_commutes
from api.services import conversation_tools as tools_module
from api.services.conversation_tools import ConversationTools
from api.services.recommendations import RecommendationService


@pytest.mark.parametrize('mode', ['normal', 'timeout', 'timeout-validation-retry'])
def test_requested_source_material_then_durable_paused_source_and_replay(agent, monkeypatch, mode):  # noqa: F811
    repair_only_review(monkeypatch)
    failures = []
    original_log = rental_chat.logger.error
    def record_error(*args, **kwargs):
        failures.append(traceback.format_exc())
        return original_log(*args, **kwargs)
    monkeypatch.setattr(rental_chat.logger, 'error', record_error)
    injected_rejections = []
    original_validate = agent_service.validate_answer
    def reject_one_recovery_draft(answer, tools):
        if (mode == 'timeout-validation-retry' and not injected_rejections
                and '步行5分钟' in answer.reply):
            injected_rejections.append(True)
            raise ValueError('ANSWER.UNSUPPORTED_TRAVEL_MEASUREMENT: secret provider payload must never be logged')
        return original_validate(answer, tools)
    monkeypatch.setattr(agent_service, 'validate_answer', reject_one_recovery_draft)
    prior, base, _ = tools_for_priority()
    state = prior.state.model_copy(update={'values': (*prior.state.values, PreferenceValue(
        field='cooking.required', value=True, strength='hard', source_message_id='owned-cooking',
        evidence_text='实际需要正常做饭'))})
    safe_text = '这间小房980/月，限一人。可以正常做饭。无屋主同住。'
    other_text = '两个人住1200一个月，单人价格请询问。普通房不可以煮 ✔ 步行5分钟到车站。空调仅限晚上8小时，on timer，超额冷气费$5/hour。'
    safe = base.model_copy(update={'description': safe_text, 'cooking_allowed': True,
        'advisor_evidence': advert(safe_text, tags=('可煮',)).advisor_evidence})
    other = base.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(),
        'title': 'PendingConflict', 'address': 'PendingConflict', 'description': other_text,
        'monthly_rent_sgd': Decimal(1200),
        'advisor_evidence': advert(other_text, tags=('可煮',)).advisor_evidence})
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = state.model_dump(mode='json')
        task.preference_revision = state.revision
    original_execute = ConversationTools.execute
    work, routes = [], []

    def execute(self, call, **kwargs):
        work.append(call.tool)
        if isinstance(call, SearchHomes):
            from api.services.search import _projection_metadata
            self.search_result = inventory(safe, other).model_copy(update={'projection': _projection_metadata(kwargs['session'])})
            self.search_identity = state_identity(self.state)
            self.search_request = ListingSearchRequest(destination_anchors=('NUS',))
            self.search_locality = SimpleNamespace(reference_address='NUS University Hall', disclosure=lambda: {'reference_address': 'NUS University Hall'})
            self.search_diagnostics = {}
            self.comparison_providers = (object(), object())
            self.observed_listing_ids.update((safe.listing_id, other.listing_id))
            return {'status': 'succeeded', 'catalog_revision': self.search_result.projection.catalog_revision,
                'listings': [self.card(item, detail=True) for item in (safe, other)]}
        return original_execute(self, call, **kwargs)

    monkeypatch.setattr(ConversationTools, 'execute', execute)

    def measured(*args, **kwargs):
        key = kwargs['listing_id']; routes.append(key)
        assert key == safe.listing_id  # canonical conflict admission is NOT relaxed
        value = deepcopy(prior.observations['route']); value.pop('tool')
        value['listing'] = {'listing_id': str(key), 'observation_id': str(safe.observation_id)}
        value['preference_identity'] = state_identity(kwargs['validated_state'])
        value['binding'].update(task_id=str(agent.task), catalog_revision=kwargs['catalog_fence'],
            listing_id=str(key), observation_id=str(safe.observation_id), preference_revision=kwargs['preference_revision'])
        return value

    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', measured)
    agent.actions.append({'action': 'tools', 'calls': [{'tool': 'listings.search'}]})
    runtime = rental_chat.AgentRuntime
    if mode != 'normal':
        class TimeoutFinalAuthor(runtime):
            def generate_structured(self, **kwargs):
                if kwargs.get('schema_name') == 'rental_agent_answer_review':
                    raise LLMRuntimeError(LLMErrorCode.TIMEOUT)
                return super().generate_structured(**kwargs)
        monkeypatch.setattr(rental_chat, 'AgentRuntime', TimeoutFinalAuthor)
    agent.actions.append(LLMRuntimeError(LLMErrorCode.TIMEOUT) if mode != 'normal' else
        {'action': 'answer', 'intent': 'preview', 'reply': '先保留这一套。', 'listing_ids': [str(safe.listing_id)]})
    mid = uuid4().hex
    message = '条件不变，继续比较房间和路线，为什么保留这套？请说明其他已读来源的具体阻碍，尤其空调使用时段、定时器与额外冷气费。'
    response = post(agent, message, message_id=mid, revision=state.revision)
    assert response.status_code == 200, response.text + str(failures)
    body = response.json()
    if proof_dir := os.getenv('V9B_SOURCE_FACET_PROOF_DIR'):
        capture = Path(proof_dir) / f'{mode}-producer-raw.private.json'
        assert not capture.exists()
        capture.write_text(json.dumps(body, ensure_ascii=False, indent=2))
        capture.chmod(0o600)
    assert body['conversation_agent']['final_answer_valid'], json.dumps(body, ensure_ascii=False)
    assert '来源表述冲突' in body['reply'] and '可煮' in body['reply'] and '不可以煮' in body['reply']
    assert '做饭条件与实际入住条件不符' not in body['reply']
    assert '步行5分钟' in body['reply'] and '空调仅限晚上8小时，on timer，超额冷气费$5/hour。' in body['reply']
    assert '8小时' in body['reply'] and 'timer' in body['reply'] and '$5/hour' in body['reply']
    assert 'PendingConflict' in body['reply'] and '不是适合你的房源推荐' in body['reply']
    assert body['advisor']['candidate_ids'] == [str(safe.listing_id)]
    assert routes == [safe.listing_id] and work == ['listings.search', 'commute.compare']
    if mode != 'normal':
        assert 'LLM.TIMEOUT' in body['conversation_agent']['errors']
    with agent.factory() as session:
        closure = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.requirement_update_closure'))
        assert closure.payload['source_facet_delivery']['material_delivery_complete'] is True
        assert closure.payload['source_facet_delivery']['all_requested_facts_known'] is False
        rejected_events = [event.payload for event in session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.delivery_rejected'))]
        if mode == 'timeout-validation-retry':
            assert injected_rejections == [True] and len(rejected_events) == 1
            assert rejected_events[0]['code'] == 'ANSWER.UNSUPPORTED_TRAVEL_MEASUREMENT'
            assert rejected_events[0]['no_new_calls'] is True
            assert 'secret' not in json.dumps(rejected_events)
        snap = session.scalar(select(RentalRecommendationSnapshot).where(
            RentalRecommendationSnapshot.workflow_run_id == body['workflow_run_id']))
        assert snap.response_payload == body['recommendation']
        current = RecommendationService(session).current(user_id=USER_ID, task_id=agent.task).json_payload()
        assert current['preview'] == body['recommendation']['preview']
        turn = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
        assert turn.assistant_reply == body['reply']
    old_calls, old_work = len(agent.calls), list(work)
    replay = post(agent, message, message_id=mid, revision=state.revision)
    assert replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    assert len(agent.calls) == old_calls and work == old_work and routes == [safe.listing_id]

    # Persisted disclosed diagnostic source, not hidden retrieval, grants this
    # exact paused original-source read only, never new discovery/route work.
    reads = []
    def named_only(self, call, **kwargs):
        assert isinstance(call, ReadHome) and call.listing_id == other.listing_id
        reads.append(call.listing_id)
        return original_execute(self, call, **kwargs)
    def source_inventory(session, request, **kwargs):
        from api.services.search import _projection_metadata
        return inventory(other).model_copy(update={'projection': _projection_metadata(session)})
    monkeypatch.setattr(ConversationTools, 'execute', named_only)
    monkeypatch.setattr(tools_module, 'search_listings', source_inventory)
    monkeypatch.setattr(rental_chat, 'AgentRuntime', runtime)
    agent.actions.clear()
    agent.actions.append({'action': 'answer', 'intent': 'advise', 'reply': '只核对指定原文。'})
    consumer_message = '保持暂停，只核对刚刚提到的PendingConflict广告原文，不找新房不查路线。'
    consumer_mid = uuid4().hex
    consumer = post(agent, consumer_message, message_id=consumer_mid, revision=body['preference_revision'])
    assert consumer.status_code == 200, consumer.text
    cb = consumer.json()
    assert cb['conversation_agent']['final_answer_valid'] and reads == [other.listing_id]
    assert other_text in cb['reply'].replace('\n', '') and '不作适合推荐' in cb['reply']
    card = cb['recommendation']['preview'][0]
    assert card['satisfied'] == [] and card['why_suitable'] is None
    assert len(card['tradeoffs']) == 1 and '来源表述冲突' in card['tradeoffs'][0]
    with agent.factory() as session:
        events = list(session.scalars(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id == cb['workflow_run_id'])))
        consumer_snap = session.scalar(select(RentalRecommendationSnapshot).where(
            RentalRecommendationSnapshot.workflow_run_id == cb['workflow_run_id']))
        assert consumer_snap.response_payload == cb['recommendation']
        consumer_current = RecommendationService(session).current(user_id=USER_ID, task_id=agent.task).json_payload()
        assert consumer_current['preview'] == cb['recommendation']['preview']
        assert any(e.event_type == 'assistance.search_mode' and e.payload['paused']
            and e.payload['source_message_id'] == consumer_mid for e in events)
    calls = len(agent.calls)
    replay = post(agent, consumer_message, message_id=consumer_mid, revision=body['preference_revision'])
    assert replay.json()['replayed'] and replay.json()['reply'] == cb['reply']
    assert len(agent.calls) == calls and reads == [other.listing_id] and routes == [safe.listing_id]
    with agent.factory() as session:
        for result in (body, cb):
            assert len(list(session.scalars(select(RentalRecommendationSnapshot).where(
                RentalRecommendationSnapshot.workflow_run_id == result['workflow_run_id'])))) == 1
            assert len(list(session.scalars(select(RentalPreferenceTurn).where(
                RentalPreferenceTurn.workflow_run_id == result['workflow_run_id'])))) == 1
    if proof_dir := os.getenv('V9B_SOURCE_FACET_PROOF_DIR'):
        path = Path(proof_dir) / f'{mode}-source-conflict-producer-consumer.private.json'
        assert not path.exists()
        path.write_text(json.dumps({'producer': body, 'producer_snapshot': snap.response_payload,
            'producer_delivery_rejections': rejected_events,
            'producer_current': current, 'producer_route_ids': list(map(str, routes)),
            'producer_work': old_work, 'consumer': cb, 'consumer_snapshot': consumer_snap.response_payload,
            'consumer_current': consumer_current, 'consumer_reads': list(map(str, reads)),
            'consumer_replay': replay.json(), 'producer_replay_no_new_work': True,
            'consumer_replay_no_new_work': True, 'unchanged_fixture_limits': agent.original_limits,
            'consumer_persisted_events': [{'type': e.event_type, 'payload': e.payload} for e in events],
            'external_model_provider': 'mocked, no external network calls'}, ensure_ascii=False, indent=2))
        path.chmod(0o600)


def test_actual_owned_facet_comparison_is_current_fact_only_and_replay_is_exact(agent, monkeypatch):  # noqa: F811
    from test_rental_owned_comparison_postgres import GOLD, setup_displayed

    from api.domain.conversation_agent import ReadHome
    rows_gold = deepcopy(GOLD['rows'])
    full_policy = '小房空调每晚最多8小时，必须on timer，超时冷气费$5/hour。'
    rows_gold[1]['description'] += '。' + full_policy
    rows, first = setup_displayed(agent, monkeypatch, rows_gold=rows_gold)
    original_execute = ConversationTools.execute
    reads = []
    def owned_only(self, call, **kwargs):
        assert isinstance(call, ReadHome) and call.listing_id in {row.listing_id for row in rows}
        reads.append(call.listing_id)
        return original_execute(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', owned_only)
    agent.actions.append({'action': 'tools', 'calls': [
        {'tool': 'listings.detail', 'listing_id': str(row.listing_id)} for row in rows]})
    mid = uuid4().hex
    message = '只比较刚才的两套，不找新房，不重新算通勤。请具体说明已读广告的空调使用时段、定时器与额外冷气费。'
    response = post(agent, message, message_id=mid, revision=first['preference_revision'])
    assert response.status_code == 200, response.text
    body = response.json()
    if proof_dir := os.getenv('V9B_SOURCE_FACET_PROOF_DIR'):
        raw_capture = Path(proof_dir) / 'owned-raw-response.private.json'
        assert not raw_capture.exists()
        raw_capture.write_text(json.dumps(body, ensure_ascii=False, indent=2))
        raw_capture.chmod(0o600)
    assert body['conversation_agent']['final_answer_valid'] and full_policy in body['reply']
    assert set(reads) == {row.listing_id for row in rows} and len(reads) == 2
    assert not body['advisor']['candidate_ids'] and not body['conversation_agent']['selected_commute_coverage']
    assert all(card['why_suitable'] is None for card in body['recommendation']['preview'])
    with agent.factory() as session:
        snapshot = session.scalar(select(RentalRecommendationSnapshot).where(
            RentalRecommendationSnapshot.workflow_run_id == body['workflow_run_id']))
        turn = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
        closure = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.requirement_update_closure'))
        assert snapshot.response_payload == body['recommendation'] and turn.assistant_reply == body['reply']
        assert closure.payload['source_facet_delivery']['material_delivery_complete'] is True
    calls = len(agent.calls)
    replay = post(agent, message, message_id=mid, revision=first['preference_revision'])
    assert replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    assert len(agent.calls) == calls and len(reads) == 2
    if proof_dir := os.getenv('V9B_SOURCE_FACET_PROOF_DIR'):
        proof = Path(proof_dir) / 'owned-facet-persisted-replay.private.json'
        assert not proof.exists()
        proof.write_text(json.dumps({'body': body, 'snapshot': snapshot.response_payload,
            'reply': turn.assistant_reply, 'closure': closure.payload, 'exact_replay': replay.json(),
            'read_ids': list(map(str, reads)), 'limits': agent.original_limits,
            'external_calls': 'all model/providers mocked; no search/route in owned comparison'}, ensure_ascii=False, indent=2))
        proof.chmod(0o600)

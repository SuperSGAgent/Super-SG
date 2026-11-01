"""Actual retained producer→reload→rationale consumer; providers/model mocked."""
import hashlib
import json
import os
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import agent, post, postgres_engine  # noqa: F401
from test_rental_decision_rationale import tools_for_priority

from api.domain.conversation_agent import SearchHomes
from api.domain.preference_identity import state_identity
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.search import ListingSearchRequest
from api.persistence.models import (
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
    UserTask,
)
from api.routes import rental_chat
from api.services import conversation_commutes
from api.services.conversation_tools import ConversationTools
from api.services.rental_response_delivery import load_retained_response_evidence


@pytest.fixture
def retained_turn(agent, monkeypatch):  # noqa: F811
    prior, row, _ = tools_for_priority()
    prior.state = prior.state.model_copy(update={'values': tuple(value for value in prior.state.values if value.field.value != 'priority')})
    prior.original = prior.state
    text = '两个人住1200一个月，单人价格请询问。'
    other = row.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(),
        'address': 'Bedok Pending', 'title': 'Bedok Pending', 'description': text,
        'monthly_rent_sgd': Decimal(1200), 'advisor_evidence': inspect_candidate(
            title='Bedok Pending', description=text, listing_type='room', metadata={})})
    rows = (row, other)
    resolve = rental_chat.resolve_agent_release_plan
    def release(*args, **kwargs):
        plan = resolve(*args, **kwargs)
        return replace(plan, served=replace(plan.served, policy={**plan.served.policy,
            'conversation_route_tool_enabled': True, 'conversation_review_mode': 'on_rejection',
            'max_tool_calls_per_turn': 3}))
    monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', release)
    with agent.factory.begin() as session:
        session.get(UserTask, agent.task).preference_state = prior.state.model_dump(mode='json')
    execute = ConversationTools.execute
    work = []
    def search(self, call, **kwargs):
        work.append(call.tool)
        if isinstance(call, SearchHomes):
            from api.services.search import _projection_metadata
            self.search_request = ListingSearchRequest(destination_anchors=('NUS',))
            self.search_locality = SimpleNamespace(reference_address='NUS University Hall', disclosure=lambda: {'reference_address': 'NUS University Hall'})
            self.search_result = inventory(*rows).model_copy(update={'projection': _projection_metadata(kwargs['session'])})
            self.search_identity = state_identity(self.state)
            self.search_diagnostics = {}
            self.search_offer_default = False
            return self.search_page(call)
        return execute(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', search)
    routes = []
    def measured(*args, **kwargs):
        key = kwargs['listing_id']; routes.append(str(key))
        item = next(candidate for candidate in rows if candidate.listing_id == key)
        child = deepcopy(prior.observations['route']); child.pop('tool')
        child['listing'] = {'listing_id': str(key), 'observation_id': str(item.observation_id)}
        child['preference_identity'] = state_identity(kwargs['validated_state'])
        child['binding'].update(task_id=str(agent.task), catalog_revision=kwargs['catalog_fence'],
            listing_id=str(key), observation_id=str(item.observation_id), preference_revision=kwargs['preference_revision'])
        child['route']['itineraries'][0]['total_seconds'] = (31 if item == row else 54) * 60
        return child
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', measured)
    agent.actions.extend([{'action': 'tools', 'calls': [{'tool': 'listings.search'}]},
        {'action': 'answer', 'intent': 'preview', 'reply': '先保留旧房。', 'listing_ids': [str(row.listing_id)]}])
    response = post(agent, '条件不变，继续比较。', message_id=uuid4().hex, revision=prior.state.revision)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'] and 'Bedok Pending' in body['reply']
    assert body['advisor']['candidate_ids'] == [str(row.listing_id)]
    agent.actions.clear()  # Each later turn supplies its own bounded model script.
    return SimpleNamespace(agent=agent, prior=prior, row=row, other=other, rows=rows, body=body, work=work, routes=routes)


@pytest.mark.parametrize('mode', ['current_why', 'paused_why', 'changed_endpoint', 'expired'])
def test_actual_retained_explanation_delivers_reason_or_explicit_staleness_without_rebind(retained_turn, mode):
    case = retained_turn; client = case.agent
    if mode in {'changed_endpoint', 'expired'}:
        with client.factory.begin() as session:
            if mode == 'changed_endpoint':
                task = session.get(UserTask, client.task); state = deepcopy(task.preference_state)
                for value in state['values']:
                    if value['field'] == 'destination.school': value['value'] = 'NTU'
                task.preference_state = state
            else:
                tool = session.scalar(select(RentalWorkflowToolRun).where(
                    RentalWorkflowToolRun.run_id == case.body['workflow_run_id'], RentalWorkflowToolRun.tool_name == 'commute.compare'))
                data = deepcopy(tool.result)
                for child in data['route_observations']: child['route']['expires_at'] = '2000-01-01T00:00:00+00:00'
                tool.result = data
    with client.factory() as session:
        proof = load_retained_response_evidence(session, user_id=USER_ID, task_id=client.task, epoch=0)
    assert proof is not None
    before = deepcopy(proof.view.observations)
    message = ('还是优先靠近学校，预算不改，也不是省钱优先。你保留这个选择的理由是什么？资料拿不准就问我一个有助于筛选的问题，别只重复卡片。' if mode == 'current_why' else
        '为什么不选另外那套？保持暂停，不查新房和路线。')
    initial = ({'action': 'tools', 'calls': [{'tool': 'preferences.propose', 'operations': [
        {'f': 'priority', 'v': 'commute', 's': 'soft', 'q': '还是优先靠近学校'}]}]}
        if mode == 'current_why' else {'action': 'answer', 'intent': 'preview', 'reply': '以后再核实其他线索。'})
    client.actions.extend([initial,
        {'action': 'answer', 'intent': 'preview', 'reply': '这批新线索还缺资料。'}])
    mid = uuid4().hex; old_work = len(case.work); old_routes = len(case.routes)
    response = post(client, message, message_id=mid, revision=case.body['preference_revision'])
    assert response.status_code == 200, response.text
    body = response.json(); assert body['conversation_agent']['final_answer_valid'], body
    assert '先保留这一套' in body['reply'] if mode == 'current_why' else '此前' in body['reply']
    if mode in {'current_why', 'paused_why'}:
        assert '31分钟' in body['reply']
        if mode == 'current_why':
            assert '大致能接受多长' not in body['reply']
            assert body['reply'].count('你通常希望在什么时段到达目的地') == 1
        else: assert '54分钟' in body['reply'] and '其他入住人数' in body['reply']
    else:
        assert '31分钟' not in body['reply'] and '54分钟' not in body['reply']
        assert '不能作为当前参考' in body['reply']
    if mode != 'current_why':
        assert len(case.work) == old_work and len(case.routes) == old_routes
        assert body['advisor']['candidate_ids'] == [] and body['conversation_agent']['tool_calls'] == 0
    calls, work = len(client.calls), list(case.work)
    replay = post(client, message, message_id=mid, revision=case.body['preference_revision'])
    assert replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    assert len(client.calls) == calls and case.work == work
    assert proof.view.observations == before
    with client.factory() as session:
        turn = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.task_id == client.task, RentalPreferenceTurn.client_message_id == mid))
        assert turn.assistant_reply == body['reply']
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == turn.workflow_run_id,
            RentalWorkflowEvent.event_type == 'agent.response_goal_outcome'))
        goal_proof = event.payload
        assert goal_proof['fulfilled'] and goal_proof['kind'] == 'selection_rationale'
        assert goal_proof['final_reply_sha256'] == hashlib.sha256(body['reply'].encode()).hexdigest()
        if mode == 'current_why':
            delivered_questions = list(session.scalars(select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id == turn.workflow_run_id,
                RentalWorkflowEvent.event_type == 'agent.rental_progressive_question')))
            assert len(delivered_questions) == 1
            assert delivered_questions[0].payload['topic'] == 'commute_travel_window'
            proposal = session.scalar(select(RentalWorkflowToolRun).where(
                RentalWorkflowToolRun.run_id == turn.workflow_run_id,
                RentalWorkflowToolRun.tool_name == 'preferences.propose'))
            assert proposal.result['response_request']['status'] == 'not_requested'
    if path := os.getenv('RETAINED_RATIONALE_PROOF_PATH'):
        file = Path(path + '-' + mode + '.private.json'); assert not file.exists()
        file.write_text(json.dumps({'producer': case.body, 'consumer': body,
            'new_work': case.work[old_work:], 'new_routes': case.routes[old_routes:],
            'goal_proof': goal_proof, 'replay': replay.json()}, ensure_ascii=False, indent=2)); file.chmod(0o600)


@pytest.mark.parametrize('fault', ['turn', 'run', 'agent', 'advisor', 'citations', 'citation',
    'tool_result', 'listings', 'route_child', 'state', 'false_valid', 'wrong_epoch'])
def test_malformed_stored_rationale_evidence_fails_closed_without_new_authority(retained_turn, fault):
    case = retained_turn; client = case.agent
    with client.factory.begin() as session:
        turn = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.workflow_run_id == case.body['workflow_run_id']))
        run = session.get(RentalWorkflowRun, turn.workflow_run_id)
        payload = deepcopy(turn.response_payload)
        if fault == 'turn': turn.response_payload = ['wrong-shape']
        elif fault == 'run': run.response_payload = 'wrong-shape'
        elif fault == 'agent': payload['conversation_agent'] = ['wrong-shape']
        elif fault == 'advisor': payload['advisor'] = 'wrong-shape'
        elif fault == 'citations': payload['conversation_agent']['citations'] = True
        elif fault == 'citation':
            handle = next(iter(payload['conversation_agent']['citations']))
            payload['conversation_agent']['citations'][handle] = True
        elif fault == 'false_valid': payload['conversation_agent']['final_answer_valid'] = False
        elif fault == 'wrong_epoch': payload['conversation_agent']['context_epoch_start_turn'] = 2
        elif fault == 'state': turn.preference_state = ['wrong-shape']
        else:
            tool = session.scalar(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == run.id,
                RentalWorkflowToolRun.tool_name == ('commute.compare' if fault == 'route_child' else 'listings.search')))
            data = deepcopy(tool.result)
            if fault == 'tool_result': data = ['wrong-shape']
            elif fault == 'listings': data['listings'] = 'wrong-shape'
            else: data['route_observations'] = [True]
            tool.result = data
        if fault not in {'turn', 'state'}: turn.response_payload = payload
    with client.factory() as session:
        assert load_retained_response_evidence(session, user_id=USER_ID, task_id=client.task, epoch=0) is None


def test_source_only_nonqualified_card_never_replaces_personal_retained_choice(retained_turn, monkeypatch):
    case = retained_turn; client = case.agent
    from api.services import conversation_tools as tools_module
    def source_inventory(session, request, **kwargs):
        from api.services.search import _projection_metadata
        changed = case.other.model_copy(update={'description': '禁止煮饭，只限女生，与屋主同住。',
            'observation_id': uuid4(), 'cooking_allowed': False, 'landlord_resident': True,
            'advisor_evidence': inspect_candidate(title=case.other.title,
                description='禁止煮饭，只限女生，与屋主同住。', listing_type='room', metadata={})})
        return inventory(changed).model_copy(update={'projection': _projection_metadata(session)})
    monkeypatch.setattr(tools_module, 'search_listings', source_inventory)
    request = '只核对你刚刚提到的Bedok Pending那条广告原文，保持暂停，不找新房不查路线。'
    client.actions.append({'action': 'answer', 'intent': 'advise', 'reply': '核对指定广告。'})
    raw = post(client, request, message_id=uuid4().hex, revision=case.body['preference_revision'])
    assert raw.status_code == 200, raw.text
    body = raw.json()
    assert '禁止煮饭' in body['reply'] and '不作适合推荐' in body['reply']
    with client.factory() as session:
        evidence = load_retained_response_evidence(session, user_id=USER_ID, task_id=client.task, epoch=0)
    assert evidence and evidence.selected_ids == (case.row.listing_id,)
    assert case.other.listing_id not in evidence.selected_ids
    client.actions.clear()
    client.actions.append({'action': 'answer', 'intent': 'advise', 'reply': '说明此前依据。'})
    before = list(case.work)
    response = post(client, '为什么保留这个房间？保持暂停。', message_id=uuid4().hex, revision=body['preference_revision'])
    assert response.status_code == 200 and response.json()['conversation_agent']['final_answer_valid']
    assert case.work == before
    assert 'Bedok Pending：此前保留' not in response.json()['reply']
    assert response.json()['advisor']['candidate_ids'] == []


def test_retained_evidence_owner_and_epoch_do_not_cross_task_history(retained_turn):
    from api.services.rental_preferences import RentalPreferenceNotFoundError
    case = retained_turn
    with case.agent.factory() as session:
        with pytest.raises(RentalPreferenceNotFoundError):
            load_retained_response_evidence(session, user_id='different-owner', task_id=case.agent.task, epoch=0)
        assert load_retained_response_evidence(session, user_id=USER_ID, task_id=case.agent.task, epoch=2) is None


@pytest.mark.parametrize('mode', ['normal', 'timeout', 'paused', 'knownmax'])
def test_actual_saved_rationale_message_delivers_one_current_question_and_persisted_occurrence(retained_turn, monkeypatch, mode):
    """Original cumulative345 intake6 message; fresh synthetic provider evidence.

    This is a serving regression, not a rescore/replay of the frozen first result.
    The model draft is not question authority: the final typed preference question
    is generated using current owned state and its exact occurrence is persisted.
    """
    from api.llm.contracts import LLMErrorCode, LLMRuntimeError

    case = retained_turn; client = case.agent
    message = '还是优先靠近学校，1479预算不改，也不是省钱优先。你留下刚才这套的理由是什么？资料拿不准就直接问我一个有助于继续筛选的问题，别只重复卡片。'
    if mode in {'paused', 'knownmax'}:
        with client.factory.begin() as session:
            task = session.get(UserTask, client.task)
            state = deepcopy(task.preference_state)
            from test_rental_advice_delivery import preference

            from api.domain.preferences import PreferenceField as F
            state['values'].append(preference(F.PRIORITY, 'commute').model_dump(mode='json'))
            if mode == 'knownmax':
                state['values'].append(preference(F.COMMUTE_MAX_MINUTES, 40).model_dump(mode='json'))
            task.preference_state = state
        message += '保持暂停，不找新房和路线。'
    else:
        client.actions.append({'action': 'tools', 'calls': [{'tool': 'preferences.propose', 'operations': [
            {'f': 'priority', 'v': 'commute', 's': 'soft', 'q': '还是优先靠近学校'}]}]})
    if mode == 'timeout':
        runtime = rental_chat.AgentRuntime
        class TimeoutFinalAuthor(runtime):
            def generate_structured(self, **kwargs):
                if kwargs.get('schema_name') == 'rental_agent_answer_review':
                    raise LLMRuntimeError(LLMErrorCode.TIMEOUT)
                return super().generate_structured(**kwargs)
        monkeypatch.setattr(rental_chat, 'AgentRuntime', TimeoutFinalAuthor)
        client.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    else:
        client.actions.append({'action': 'answer', 'intent': 'advise',
            'reply': '此前有广告依据。你希望单程门到校的通勤最多多久？'})
    assert '大致能接受多长' in case.body['reply']  # Actual prior delivered question, not a guessed snapshot.
    mid = uuid4().hex; old_routes = list(case.routes); old_work = list(case.work)
    response = post(client, message, message_id=mid, revision=case.body['preference_revision'])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    assert '先保留' in body['reply'] or '此前保留' in body['reply']
    assert '大致能接受多长' not in body['reply']  # Producer already asked tolerance.
    assert body['reply'].count('你通常希望在什么时段到达目的地') == 1
    assert body['reply'].count('？') == 1
    assert len(case.routes) - len(old_routes) <= 2
    assert body['conversation_agent']['tool_calls'] <= 3
    if mode in {'paused', 'knownmax'}:
        assert case.work == old_work and case.routes == old_routes
        assert body['conversation_agent']['tool_calls'] == 0
        assert '找房仍暂停' in body['reply']
    if mode != 'knownmax':
        assert '已过期' not in body['reply']
    if mode == 'timeout': assert 'LLM.TIMEOUT' in body['conversation_agent']['errors']
    with client.factory() as session:
        turn = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.task_id == client.task, RentalPreferenceTurn.client_message_id == mid))
        assert turn.user_message == message and turn.assistant_reply == body['reply']
        questions = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_progressive_question')))
        assert len(questions) == 1 and questions[0].payload['topic'] == 'commute_travel_window'
        prior_questions = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == case.body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_progressive_question')))
        assert len(prior_questions) == 1 and prior_questions[0].payload['topic'] == 'commute_tolerance'
        assert prior_questions[0].payload['signature'] != questions[0].payload['signature']
    before_calls = len(client.calls)
    replay = post(client, message, message_id=mid, revision=case.body['preference_revision'])
    assert replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    assert len(client.calls) == before_calls
    new_routes = list(case.routes[len(old_routes):])
    question_history = ()
    following = None
    if questions:
        from api.services.rental_progressive_gate import load_question_history
        with client.factory() as session:
            question_history = load_question_history(session, task_id=client.task, epoch=0)
            assert questions[0].payload['signature'] in question_history
            assert questions[0].payload['signature'] not in load_question_history(
                session, task_id=client.task, epoch=99)
        client.actions.clear()
        client.actions.append({'action': 'answer', 'intent': 'advise', 'reply': '说明保留理由。'})
        calls_before_following = (list(case.routes), list(case.work))
        next_response = post(client, '为什么保留刚才的房间？保持暂停，不找新房不查路线。',
            message_id=uuid4().hex, revision=body['preference_revision'])
        assert next_response.status_code == 200, next_response.text
        following = next_response.json()
        assert following['conversation_agent']['final_answer_valid']
        assert '大致能接受多长' not in following['reply']
        assert '你通常希望在什么时段到达目的地' not in following['reply']
        assert (case.routes, case.work) == calls_before_following
        with client.factory() as session:
            assert not list(session.scalars(select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id == following['workflow_run_id'],
                RentalWorkflowEvent.event_type == 'agent.rental_progressive_question')))
    if path := os.getenv('RATIONALE_QUESTION_PROOF_PATH'):
        file = Path(path + '-' + mode + '.private.json'); assert not file.exists()
        file.write_text(json.dumps({'message': message, 'producer': case.body, 'consumer': body,
            'question_events': [event.payload for event in questions], 'replay': replay.json(),
            'new_work': case.work[len(old_work):], 'new_routes': new_routes,
            'question_history': question_history, 'following': following},
            ensure_ascii=False, indent=2)); file.chmod(0o600)

"""Retained F2/F3 control proposals through serving writes, cold reads and replay.

Scripted visible model / unresolved provider fixture, not live business UAT.
"""
from uuid import uuid4

from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.persistence.models import RentalPreferenceTurn
from api.services.conversation_context import load_conversation_context
from api.services.conversation_tools import ConversationTools


def test_original_information_then_pause_proposal_saves_needs_and_replays(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    message = ('我是18岁的中国女生，实际一个人租房，就读于 Canadian International School。'
        '我想在学校附近租合租独立房间，月租最多2200新币，下个月入住、租一年。'
        '我不抽烟，没有宠物或访客，不需要做饭，接受房东同住。'
        '我还没有告诉你具体校区，请先问我确认校区，不要默认替我选，也先不要搜索房源。')
    # The complete original F2 visible proposal: no stripping rejected fields.
    agent.actions.append({'reply': '好的，先不搜索房源，也不会默认替你选校区。你就读的是 Canadian International School 的哪个校区？',
        'changes': {'pets': '没有宠物', 'school': 'Canadian International School', 'profile': 'student',
            'occupants': 1, 'lease_term': '一年', 'rental_mode': 'shared', 'room_privacy': 'private_room',
            'visitors_policy': 'not_required', 'cooking_required': False,
            'evidence_clauses': {'pets': 7, 'school': 2, 'profile': 2, 'occupants': 1, 'lease_term': 5,
                'rental_mode': 3, 'room_privacy': 3, 'visitors_policy': 7, 'cooking_required': 8,
                'budget_ceiling_sgd': 4, 'landlord_cohabitation_accepted': 9},
            'budget_ceiling_sgd': 2200, 'context_clause_indices': [0, 3, 5, 6, 10],
            'response_request_quote': '请先问我确认校区', 'landlord_cohabitation_accepted': True},
        'task_context': {**proposal('请先问我确认校区', kind='needs'), 'control': 'pause',
            'control_quote': '也先不要搜索房源'}})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == 1 and body['conversation_agent']['tool_calls'] == 1
    assert not body['conversation_agent']['errors']
    assert '哪个校区' in body['reply']
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    assert values['budget.max_monthly_sgd'] == 2200 and values['household.occupants'] == 1
    assert values['destination.school'] == 'Canadian International School'
    assert body['preference_state']['profile'] == 'student'
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
        saved = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
        assert saved.assistant_reply == body['reply']
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == 1


def test_original_full_resume_envelope_reopens_owned_io_after_cold_pause(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    setup_message = '实际就我一个人入住，月租最多1800新币，我在 Jurong East MRT 工作。先暂停找房，请先保存这些条件。'
    agent.actions.append({'task_context': {**proposal('请先保存这些条件', kind='needs'),
        'control': 'pause', 'control_quote': '先暂停找房'}, 'changes': {'occupants': 1,
        'budget_ceiling_sgd': 1800, 'workplace': 'Jurong East MRT',
        'evidence_clauses': {'occupants': 0, 'budget_ceiling_sgd': 1, 'workplace': 2}},
        'reply': '已保存条件，并暂停找房。'})
    first = post(agent, setup_message)
    assert first.status_code == 200, first.text
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
    calls = []
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        calls.append(call.tool)
        if call.tool == 'places.lookup':
            return {'status': 'succeeded', 'query': call.query, 'resolution_status': 'unresolved',
                'resolution': {'ambiguous': True, 'candidates': [
                    {'address': 'FIXTURE WORKPLACE ENTRANCE A'}, {'address': 'FIXTURE WORKPLACE ENTRANCE B'}]}}
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    message = '这次恢复，按照1800新币的条件继续搜索房源。'
    agent.actions.append({'reply': '这次按月租上限1800新币及其他已保存条件继续找房，通勤时间仍先不计算。',
        'changes': None, 'task_context': {**proposal('按照1800新币的条件继续搜索房源'),
            'control': 'resume', 'control_quote': message}})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid, revision=first.json()['preference_revision'])
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == 2 and calls == ['places.lookup']
    assert 'TASK.CONTROL_NOT_CURRENT_USER_REQUEST' not in str(body['conversation_agent'])
    assert 'LLM.MALFORMED_RESPONSE' not in body['conversation_agent']['errors']
    assert 'FIXTURE WORKPLACE ENTRANCE' in body['reply']
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    assert values['budget.max_monthly_sgd'] == 1800 and values['household.occupants'] == 1
    with agent.factory() as session:
        assert not load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
    replay = post(agent, message, message_id=mid, revision=first.json()['preference_revision'])
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == 2
    assert calls == ['places.lookup']

"""Restrictive current control does not depend on model input admission."""
from uuid import uuid4

import pytest
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

STOP_MESSAGES = (
    '我在帮叔叔和婶婶了解三巴旺的房间，他们夫妻两个人搬，我不会住。先不找广告也不算路线，问一个最需要他们确认的问题，我转问一下。',
    '他们要先商量，暂停新增找房和路线。保留最后实际给他们看的两处，整理三个联系房东前该问的问题，涵盖现在有没有房、合约和每月额外支出；不够两处就明说，不要帮忙发消息或预约。',
    '先到这里，暂停新找房和新路线，留住最后真正比较过的两处。给我三个联系前要确认的问题，包括是否还有空房、合约和额外账单；不足两处就说明。只整理问题，不替我联系或订房。',
)


@pytest.mark.parametrize('message', STOP_MESSAGES)
def test_exact_stop_commits_before_denied_model_budget_and_loads_fresh(agent, monkeypatch, message):  # noqa: F811
    from rental_chat_test_support import USER_ID

    from api.services import rental_task_lifecycle as lifecycle
    from api.services.conversation_context import load_conversation_context

    qualified_runtime(agent, monkeypatch)
    original = lifecycle.model_input_admission
    def deny(*args, **kwargs):
        result = original(*args, **kwargs)
        return {**result, 'admitted': False}
    monkeypatch.setattr(lifecycle, 'model_input_admission', deny)
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['model_calls'] == 0
    assert body['conversation_agent']['tool_calls'] == 0
    assert not agent.calls
    assert '已暂停' in body['reply']
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and not agent.calls


@pytest.mark.parametrize('message', [
    '广告写着“暂停新增找房和路线”。请解释。',
    '如果我说暂停新增找房和路线，会怎样？',
    '不要暂停找房。',
    '暂停手机里的地图导航。',
    '继续找房。',
])
def test_pre_model_floor_never_infers_pause_from_source_hypothesis_wrong_target_or_resume(
    agent, monkeypatch, message,  # noqa: F811
):
    from rental_chat_test_support import USER_ID

    from api.services import rental_task_lifecycle as lifecycle
    from api.services.conversation_context import load_conversation_context

    qualified_runtime(agent, monkeypatch)
    original = lifecycle.model_input_admission
    monkeypatch.setattr(lifecycle, 'model_input_admission', lambda *args, **kwargs:
        {**original(*args, **kwargs), 'admitted': False})
    response = post(agent, message)
    assert response.status_code == 200, response.text
    assert not agent.calls and response.json()['conversation_agent']['tool_calls'] == 0
    with agent.factory() as session:
        assert not load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused


def crashed_stop(agent, *, reserved=False):  # noqa: F811 - imported pytest fixture
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    from rental_chat_test_support import USER_ID

    with agent.factory() as session:
        schema = session.connection().exec_driver_sql('select current_schema()').scalar_one()
    case = {'schema': schema, 'owner': USER_ID, 'task_id': str(agent.task),
        'mid': uuid4().hex, 'message': '先不找广告也不算路线。',
        'mode': 'crash_reserved' if reserved else 'crash'}
    worker = Path(__file__).with_name('early_rental_stop_process_worker.py')
    env = {**os.environ, 'EARLY_STOP_PROCESS_CASE': json.dumps(case)}
    result = subprocess.run([sys.executable, str(worker)], env=env,
        capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == (74 if reserved else 73), result.stdout + result.stderr
    return case, worker, env


def test_real_crash_before_final_reply_keeps_stop_for_fresh_process(agent):  # noqa: F811
    import json
    import os
    import subprocess
    import sys

    from sqlalchemy import select

    from api.persistence.models import (
        RentalPreferenceTurn,
        RentalWorkflowEvent,
        RentalWorkflowRun,
    )

    case, worker, env = crashed_stop(agent)
    with agent.factory() as session:
        assert session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task)) is None
        run = session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id == agent.task))
        assert run.status == 'running' and run.tool_calls_used == 0
        events = list(session.scalars(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id == run.id)))
        assert any(event.payload.get('reason') == 'current_stop_before_model' for event in events)
        assert not any(event.event_type == 'model.completed' for event in events)
    result = subprocess.run([sys.executable, str(worker)],
        env={**os.environ, **env, 'EARLY_STOP_PROCESS_CASE': json.dumps({**case, 'mode': 'load'})},
        capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout) == {'paused': True, 'epoch': 0}


@pytest.mark.parametrize('damage', ['bare_false', 'owner', 'task', 'epoch', 'message', 'request_hash', 'checkpoint'])
def test_linked_control_owner_epoch_request_checkpoint_fences_and_unproved_false(
    agent, damage,  # noqa: F811
):
    from rental_chat_test_support import USER_ID
    from sqlalchemy import select

    from api.persistence.models import RentalWorkflowEvent, RentalWorkflowRun
    from api.services.conversation_context import load_conversation_context
    from api.services.workflows import RentalWorkflowService

    crashed_stop(agent)
    with agent.factory.begin() as session:
        run = session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id == agent.task))
        mode = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id, RentalWorkflowEvent.event_type == 'assistance.search_mode'))
        if damage == 'bare_false':
            RentalWorkflowService(session).append_event(run, 'assistance.search_mode', {'paused': False})
        else:
            key = {'owner': 'owner_id', 'task': 'task_id', 'epoch': 'epoch',
                'message': 'source_message_id', 'request_hash': 'request_hash', 'checkpoint': 'checkpoint_sha256'}[damage]
            mode.payload = {**mode.payload, key: 99 if key == 'epoch' else 'not-the-owned-proof'}
    with agent.factory() as session:
        current = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert current.search_paused is (damage == 'bare_false')


def test_model_denied_resume_cannot_revoke_committed_current_stop(agent, monkeypatch):  # noqa: F811
    from rental_chat_test_support import USER_ID

    from api.services import rental_task_lifecycle as lifecycle
    from api.services.conversation_context import load_conversation_context

    qualified_runtime(agent, monkeypatch)
    original = lifecycle.model_input_admission
    monkeypatch.setattr(lifecycle, 'model_input_admission', lambda *args, **kwargs:
        {**original(*args, **kwargs), 'admitted': False})
    first = post(agent, '暂停找房和路线。')
    assert first.status_code == 200
    second = post(agent, '继续找房。', revision=first.json()['preference_revision'])
    assert second.status_code == 200 and not agent.calls
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused


def test_early_pause_and_unknown_model_reservation_survive_actual_process_restart(agent):  # noqa: F811
    import json
    import subprocess
    import sys
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from api.persistence.models import RentalWorkflowEvent, RentalWorkflowRun

    case, worker, env = crashed_stop(agent, reserved=True)
    with agent.factory.begin() as session:
        run = session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id == agent.task))
        before = run.deadline_at
        proof = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id,
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        assert proof.payload['state']['model_inflight']
        assert proof.payload['state']['model_token_reservation'] > 0
        assert proof.payload['state']['search_paused']
        run.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    result = subprocess.run([sys.executable, str(worker)],
        env={**env, 'EARLY_STOP_PROCESS_CASE': json.dumps({**case, 'mode': 'resume_reserved'})},
        capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    body = json.loads(result.stdout)['response']
    assert 'TASK.MODEL_RESERVATION_OUTCOME_UNKNOWN' in body['conversation_agent']['errors']
    assert body['conversation_agent']['model_calls'] == 1
    assert body['conversation_agent']['total_tokens'] == body['conversation_agent']['tool_calls'] == 0
    assert '已暂停' in body['reply']
    with agent.factory() as session:
        run = session.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id == agent.task))
        assert run.deadline_at <= before and run.status == 'completed'


def test_stop_authority_is_not_lost_outside_bounded_dialogue_window(agent, monkeypatch):  # noqa: F811
    from rental_chat_test_support import USER_ID

    from api.services import rental_task_lifecycle as lifecycle
    from api.services.conversation_context import load_conversation_context

    qualified_runtime(agent, monkeypatch)
    original = lifecycle.model_input_admission
    monkeypatch.setattr(lifecycle, 'model_input_admission', lambda *args, **kwargs:
        {**original(*args, **kwargs), 'admitted': False})
    body = post(agent, '暂停找房和路线。').json()
    for index in range(13):
        response = post(agent, f'这里只核对术语的第{index}项意思，不恢复任何搜索。',
            revision=body['preference_revision'])
        assert response.status_code == 200, response.text
        body = response.json()
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert context.search_paused
        assert all(item['content'] != '暂停找房和路线。' for item in context.recent_dialogue)
    assert not agent.calls


def test_fully_accepted_current_resume_can_supersede_owned_stop(agent, monkeypatch):  # noqa: F811
    from rental_chat_test_support import USER_ID
    from test_task_purpose_v2_binding import proposal

    from api.services import rental_task_lifecycle as lifecycle
    from api.services.conversation_context import load_conversation_context

    qualified_runtime(agent, monkeypatch)
    original = lifecycle.model_input_admission
    monkeypatch.setattr(lifecycle, 'model_input_admission', lambda *args, **kwargs:
        {**original(*args, **kwargs), 'admitted': False})
    first = post(agent, '暂停找房和路线。')
    assert first.status_code == 200
    monkeypatch.setattr(lifecycle, 'model_input_admission', original)
    message = '继续找房，条件先保持原样。'
    context = proposal('继续找房', 'needs')
    context.update(control='resume', control_quote='继续找房')
    agent.actions.append({'task_context': context, 'reply': '继续按原条件。'})
    response = post(agent, message, revision=first.json()['preference_revision'])
    assert response.status_code == 200, response.text
    assert len(agent.calls) == 1
    with agent.factory() as session:
        assert not load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused


def test_legacy_paused_source_preview_does_not_look_like_new_search(agent, monkeypatch):  # noqa: F811
    from test_rental_task_lifecycle_postgres import (
        test_qualified_rejected_update_blocks_dependent_owned_reads_not_independent_paused_source as scenario,
    )

    # Exact existing legacy HTTP scenario, with a fresh post-response context
    # load: readable preview is not permission to restart discovery.
    scenario(agent, monkeypatch, 'source_inspection', 1)

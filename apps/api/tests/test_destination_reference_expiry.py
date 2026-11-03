"""Reusing an observation cannot mint a longer-lived reference in either direction."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from test_dynamic_places import point
from test_rental_constraint_fidelity import preference

from api.domain.conversation_agent import ConversationContext, LookupPlace
from api.domain.preferences import PreferenceState
from api.services.conversation_tools import ConversationTools


def test_tool_copies_actual_source_expiry_to_literal_and_admitted_alias(monkeypatch):
    import api.services.dynamic_places as places
    expiry = datetime.now(UTC) + timedelta(hours=2)
    calls = []
    def owned(*args, **kwargs):
        return SimpleNamespace(reference_expires_at=expiry,
            resolve=lambda raw: point('KHOO TECK PUAT HOSPITAL').model_copy(update={'query_text': raw}))
    def record(*args, **kwargs):
        calls.append(kwargs)
        return 'fixture-key'
    monkeypatch.setattr(places, 'OwnedPlaceLookup', owned)
    monkeypatch.setattr(places, 'record_place', record)
    state = PreferenceState(revision=1, values=(preference('destination.workplace', 'KTPH'),))
    tools = ConversationTools(ConversationContext(preferences=state), message='KTPH',
        message_id='source-expiry', user_id='owner', task_id='task', task_protocol='rental-task-context-v2')
    tools.execute(LookupPlace(tool='places.lookup', query='Khoo Teck Puat Hospital'),
        session=SimpleNamespace(commit=lambda: None), provider=SimpleNamespace())
    assert [item['raw'] for item in calls] == ['Khoo Teck Puat Hospital', 'KTPH']
    assert all(item.get('source_expires_at') == expiry for item in calls)
    assert tools.state == state


@pytest.mark.parametrize('existing_hours,source_hours,expected_hours', [
    (None, 2, 2), (20, 2, 2), (1, 2, 1), (None, None, 24), (None, 48, 24)])
def test_recording_observation_uses_earliest_real_expiry(monkeypatch, existing_hours, source_hours, expected_hours):
    import sqlalchemy

    import api.services.dynamic_places as places
    from api.services import commutes
    now = datetime(2026, 11, 2, tzinfo=UTC)
    class FrozenTime:
        @staticmethod
        def now(tz):
            return now
    monkeypatch.setattr(places, 'datetime', FrozenTime)
    monkeypatch.setattr(sqlalchemy, 'inspect', lambda session: SimpleNamespace(has_table=lambda name: True))
    monkeypatch.setattr(commutes, 'CommuteService', lambda session: SimpleNamespace(
        _owned_task=lambda user, task: SimpleNamespace(status='active'),
        _require_revision=lambda task, revision: None))
    raw = 'KTPH'
    result = point().model_copy(update={'query_text': raw})
    existing = (SimpleNamespace(expires_at=now+timedelta(hours=existing_hours), payload=result.model_dump(mode='json'))
        if existing_hours is not None else None)
    statements = []
    session = SimpleNamespace(connection=lambda: None, get=lambda model, key: existing,
        execute=lambda statement: statements.append(statement), flush=lambda: None)
    source = now+timedelta(hours=source_hours) if source_hours is not None else None
    places.record_place(session, user_id='owner', task_id='task', revision=1, raw=raw,
        resolution=result, source_expires_at=source)
    if statements:
        assert statements[0].compile().params['expires_at'] == now+timedelta(hours=expected_hours)
    else:
        assert existing.expires_at == now+timedelta(hours=expected_hours)

"""Registered tool -> committed owned reference -> independent search session/replay."""
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_advisor_routes_postgres import case, engine  # noqa: F401
from test_destination_policy_reuse import CASES, recorded_provider
from test_rental_constraint_fidelity import preference

from api.domain.conversation_agent import ConversationContext, LookupPlace
from api.domain.preferences import PreferenceState
from api.domain.search import ListingSearchRequest
from api.persistence.models import CommuteDestination, OwnedProviderResult, UserTask
from api.services.conversation_tools import ConversationTools
from api.services.dynamic_places import reference_key
from api.services.search_locality import resolve_owned_locality


@pytest.mark.parametrize('recorded', CASES, ids=lambda c: c['label'])
def test_original_lookup_persists_raw_reference_across_search_and_tool_replay(case, recorded):  # noqa: F811
    raw = recorded['raw']
    state = PreferenceState(revision=1, values=(preference(
        'destination.school' if recorded['label'] == 'F2' else 'destination.workplace', raw),))
    OwnedProviderResult.__table__.create(case.engine, checkfirst=True)
    provider, calls = recorded_provider(recorded)
    tools = ConversationTools(ConversationContext(preferences=state), message=raw,
        message_id='original-reference', user_id=case.owner, task_id=case.task_id,
        task_protocol='rental-task-context-v2')
    with Session(case.engine) as session:
        prior = session.get(UserTask, case.task_id).preference_state
        result = tools.execute(LookupPlace(tool='places.lookup', query=raw), session=session, provider=provider)
        assert result['resolution_status'] == 'resolved_reference'
        assert result['resolution'] == recorded['expected']
        assert result['query'] == raw
        observed = session.get(OwnedProviderResult, reference_key(case.owner, case.task_id, raw))
        expires = observed.expires_at
    assert len(calls) == len(recorded['attempts'])
    def never(query):
        raise AssertionError('Fresh same-owner reference must not trigger another provider lookup: '+query)
    from types import SimpleNamespace
    with Session(case.engine) as session:
        locality = resolve_owned_locality(session, ListingSearchRequest(destination_anchors=(raw,)),
            user_id=case.owner, task_id=case.task_id, preference_revision=1,
            provider=SimpleNamespace(resolve=never))
        assert locality.anchor == raw
        assert locality.reference_address == recorded['expected']['standardized_address']
        destination = session.scalar(select(CommuteDestination).where(CommuteDestination.task_id == case.task_id))
        assert destination.raw_text == raw and not destination.confirmed_by_user
        assert destination.expires_at <= expires
        assert session.get(UserTask, case.task_id).preference_state == prior
    with Session(case.engine) as session:
        replay = tools.execute(LookupPlace(tool='places.lookup', query=raw), session=session,
            provider=SimpleNamespace(resolve=never))
        for field in ('query_text', 'standardized_address', 'postal_code', 'precision',
                'ambiguous', 'candidates', 'provider', 'provider_version'):
            assert replay['resolution'][field] == result['resolution'][field]
        for field in ('latitude', 'longitude'):
            assert replay['resolution'][field] == pytest.approx(result['resolution'][field], abs=0.00000051)
        assert replay.get('reference_assumption') == result.get('reference_assumption')
        if recorded['label'] != 'F2':
            assert locality.disclosure()['assumption'] == result['reference_assumption']
        assert session.get(OwnedProviderResult, reference_key(case.owner, case.task_id, raw)).expires_at == expires
        assert session.get(UserTask, case.task_id).preference_state == prior
    assert tools.state == state


@pytest.mark.parametrize('existing_key', [False, True])
def test_short_lived_destination_projection_cannot_create_longer_literal_or_alias_cache(case, existing_key):  # noqa: F811
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    from test_dynamic_places import point

    from api.services.commutes import CommuteService
    from api.services.dynamic_places import record_place

    OwnedProviderResult.__table__.create(case.engine, checkfirst=True)
    raw = 'Khoo Teck Puat Hospital'
    alias = 'KTPH'
    now = datetime.now(UTC)
    expires = now + timedelta(hours=2)
    good = point('KHOO TECK PUAT HOSPITAL').model_copy(update={'query_text': raw})
    with Session(case.engine) as session:
        destination = CommuteService(session).resolve_destination(user_id=case.owner,
            task_id=case.task_id, kind='custom', raw_text=raw, preference_revision=1,
            provider=SimpleNamespace(resolve=lambda query: good))
        destination.expires_at = expires
        if existing_key:
            for name in (raw, alias):
                record_place(session, user_id=case.owner, task_id=case.task_id, revision=1,
                    raw=name, resolution=good.model_copy(update={'query_text': name}))
        session.commit()
    state = PreferenceState(revision=1, values=(preference('destination.workplace', alias),))
    tools = ConversationTools(ConversationContext(preferences=state), message=alias,
        message_id='reverse-expiry', user_id=case.owner, task_id=case.task_id,
        task_protocol='rental-task-context-v2')
    def never(query):
        raise AssertionError('The existing owned destination is the only observation authority')
    for _ in range(2):
        with Session(case.engine) as session:
            result = tools.execute(LookupPlace(tool='places.lookup', query=raw), session=session,
                provider=SimpleNamespace(resolve=never))
            assert result['resolution_status'] == 'resolved_reference'
            for name in (raw, alias):
                row = session.get(OwnedProviderResult, reference_key(case.owner, case.task_id, name))
                assert row.expires_at <= expires
                assert row.payload['query_text'] == name
            current = session.scalar(select(CommuteDestination).where(CommuteDestination.task_id == case.task_id))
            assert current.expires_at == expires
    assert tools.state == state

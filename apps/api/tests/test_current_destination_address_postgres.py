"""Original accepted F2 proposals, actual owned HTTP/cold read/replay, fixture provider only."""
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_current_destination_address import ORIGINAL
from test_destination_policy_reuse import CASES, recorded_provider
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_route_work_restriction_postgres import install_sources
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.domain.search import ListingSearchRequest
from api.persistence.models import (
    CommuteDestination,
    RentalWorkflowToolRun,
    UserTask,
)
from api.services import conversation_tools
from api.services.search_locality import resolve_owned_locality


@pytest.mark.parametrize('provider_building,scope', [
    ('CANADIAN INTERNATIONAL SCHOOL (LAKESIDE CAMPUS)', 'campus_and_address'),
    ('CANADIAN INTERNATIONAL SCHOOL', 'institution_and_address'),
])
def test_original_model_proposal_uses_owned_literal_address_without_renaming_school_and_cold_replays(agent, monkeypatch, provider_building, scope):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    from api.routes import rental_chat
    original_release = rental_chat.resolve_agent_release_plan
    def serving_envelope(*args, **kwargs):
        selected = original_release(*args, **kwargs)
        primary = replace(selected.served.primary, capabilities={
            **selected.served.primary.capabilities, 'chatgpt_plan': True,
            'json_schema': False, 'json_object': True})
        return replace(selected, served=replace(selected.served, primary=primary))
    monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', serving_envelope)
    # Capture ONLY the inventory functions from a temporary monkeypatch context.
    # install_sources also replaces lookup/locality, so restore those immediately.
    from api.services import conversation_commutes
    from api.services.dynamic_places import OwnedPlaceLookup
    actual_owned = OwnedPlaceLookup.resolve
    actual_locality = conversation_tools.resolve_owned_locality
    _rows, searches, _routes = install_sources(monkeypatch)
    monkeypatch.setattr(OwnedPlaceLookup, 'resolve', actual_owned)
    monkeypatch.setattr(conversation_tools, 'resolve_owned_locality', actual_locality)
    # Routes are operationally unavailable for this focused address test; no fake
    # measurement is needed to prove that actual discovery was reached.
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', lambda *a, **k: {
        'status': 'unavailable', 'message': 'Fixture has no route measurement'})
    raw_provider, calls = recorded_provider(CASES[1])
    def resolve(query):
        result = raw_provider.resolve(query)
        return result.model_copy(update={'candidates': [result.candidates[0].model_copy(update={'building': provider_building})]})
    monkeypatch.setattr(conversation_tools, 'address_provider', lambda: SimpleNamespace(resolve=resolve))
    agent.actions.append(ORIGINAL['initial_proposal'])
    first = post(agent, ORIGINAL['initial_message'])
    assert first.status_code == 200, first.text
    prior = first.json()
    assert not calls and not searches
    # A prior canonical-name reference must not swallow this newly supplied address.
    from rental_chat_test_support import USER_ID
    from test_dynamic_places import point

    from api.services.commutes import CommuteService
    from api.services.dynamic_places import record_place
    with agent.factory() as session:
        old = point('OTHER SCHOOL').model_copy(update={'query_text': ORIGINAL['canonical']})
        previous = CommuteService(session).resolve_destination(user_id=USER_ID, task_id=agent.task,
            kind='custom', raw_text=ORIGINAL['canonical'], preference_revision=prior['preference_revision'],
            provider=SimpleNamespace(resolve=lambda query: old))
        old_id = previous.id
        record_place(session, user_id=USER_ID, task_id=agent.task, revision=prior['preference_revision'],
            raw=ORIGINAL['canonical'], resolution=old)
        session.commit()
    agent.actions.append(ORIGINAL['proposal'])
    mid = uuid4().hex
    second = post(agent, ORIGINAL['message'], revision=prior['preference_revision'], message_id=mid)
    assert second.status_code == 200, second.text
    body = second.json()
    assert calls == ['649414'], body
    assert len(searches) == 1, body
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        values = {v['field']: v['value'] for v in task.preference_state['values']}
        assert values['destination.school'] == ORIGINAL['canonical']
        place = session.scalar(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'], RentalWorkflowToolRun.tool_name == 'places.lookup'))
        result = place.result
        assert result['query'] == ORIGINAL['canonical']
        assert result['resolution_status'] == 'resolved_reference'
        assert result['reference_binding']['address'] == '7 Jurong West Street 41，邮编649414'
        assert result['reference_binding']['provider_identity_scope'] == scope
        destination = session.scalar(select(CommuteDestination).where(
            CommuteDestination.task_id == agent.task, CommuteDestination.is_current.is_(True)))
        assert destination.raw_text == ORIGINAL['canonical'] and not destination.confirmed_by_user
        assert destination.id != old_id and not session.get(CommuteDestination, old_id).is_current
        assert destination.standardized_address == CASES[1]['expected']['standardized_address']
        stored_expiry = destination.expires_at
        def never(query):
            raise AssertionError('Cold locality must use the verified owned endpoint')
        cold = resolve_owned_locality(session, ListingSearchRequest(destination_anchors=(ORIGINAL['canonical'],)),
            user_id=USER_ID, task_id=agent.task, preference_revision=body['preference_revision'],
            provider=SimpleNamespace(resolve=never))
        assert cold.reference_disclosure == result['reference_assumption']
        if scope == 'institution_and_address':
            assert '标签来自用户' in cold.reference_disclosure
        assert destination.expires_at == stored_expiry
    before = len(agent.calls), len(calls), len(searches)
    replay = post(agent, ORIGINAL['message'], revision=prior['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply']
    assert before == (len(agent.calls), len(calls), len(searches))

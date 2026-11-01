"""Original strict no-context writer: durable quantity, cold read and replay."""
import json
from pathlib import Path
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import agent, postgres_engine  # noqa: F401
from test_owned_conversational_completion_postgres import cold_process_state

from api.domain.conversation_agent import UpdatePreferences
from api.persistence.models import RentalPreferenceTurn, UserTask
from api.services.conversation_context import load_conversation_context
from api.services.rental_preferences import (
    RentalPreferenceService,
    RentalPreferenceValidationError,
)

CASES = {case['id']: case for case in json.loads(
    (Path(__file__).parent / 'fixtures' / 'source32_household_count_contract.json').read_text())['cases']}
IDS = ['P01_original_selected_role_expands_only_numeric_dependency', 'P02_original_single_target_nearby_count', 'P03_generic_coordinated_roles_not_noun_whitelist', 'P04_selected_actual_numeric_clause', 'N01_source_preface_role', 'N10_competing_actual_counts', 'N12_speaker_not_actual_renter', 'N19_same_bedroom_extra_resident']


@pytest.mark.parametrize('identifier', IDS)
def test_strict_count_role_original_lane_cold_read_and_replay(agent, identifier):  # noqa: F811
    case = CASES[identifier]
    message = case['message']
    mid = uuid4().hex
    call = UpdatePreferences(tool='preferences.propose', operations=[{
        'f': 'household.occupants', 'v': case['proposed_value'], 's': 'hard', 'q': case['selected_quote']}])
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        before = (task.preference_state, task.preference_revision)
    with agent.factory.begin() as session:
        service = RentalPreferenceService(session)
        args = dict(user_id=USER_ID, task_id=agent.task, client_message_id=mid, base_revision=0,  # noqa: C408
            message=message, digest='e' * 64, patch=call.patch(0, mid, message), proposed_profile=None,
            proposed_ready=False, assistant_reply='已按原文处理人数；未继承人口属性。', model='offline-contract',
            release_id=None, fallback_used=False, agent_managed=True)
        if case['admit']:
            body = service.commit(**args)
            replay = service.commit(**args)
            assert replay['replayed'] and replay['reply'] == body['reply']
            assert replay['preference_state'] == body['preference_state']
        else:
            with pytest.raises(RentalPreferenceValidationError):
                service.commit(**args)
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        turns = list(session.scalars(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task)))
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        values = context.preferences.values
        if case['admit']:
            assert len(turns) == 1 and task.preference_revision == 1 and len(values) == 1
            value = values[0]
            assert value.field == 'household.occupants' and value.value == case['proposed_value']
            assert value.evidence_text == case['expected_evidence_text']
            assert list(value.evidence_span) == case['expected_span']
            assert message[slice(*value.evidence_span)] == value.evidence_text
            assert context.preferences.profile.value == 'general'
        else:
            assert (task.preference_state, task.preference_revision) == before
            assert not turns and not values
    cold_process_state(agent, paused=False, values=values)

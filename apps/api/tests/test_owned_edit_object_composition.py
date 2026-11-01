"""Determiner/measure/domain noun slots do not change actor attribution."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from api.domain.conversation_agent import ConversationContext, source_clauses
from api.domain.cooking_need import effective_cooking_minimum, quoted_cooking_minimum
from api.domain.preferences import PreferenceState
from api.domain.rental_need_changes import (
    ConversationWireStep,
    RentalNeedArgumentError,
    RentalNeedChanges,
)
from api.domain.rental_user_choices import project_user_choices
from api.domain.renter_actor import DeclarationStatus, renter_declarations
from api.services.conversation_tools import ConversationTools
from api.services.conversation_transport import json_step

GOLD = json.loads((Path(__file__).parent / 'fixtures/owned_edit_object_gold.json').read_text())


@pytest.mark.parametrize('case', GOLD['cases'], ids=lambda case: case['id'])
def test_independent_object_composition_preserves_actor_and_original_staged_span(case):
    message = case['message']
    actor = None
    for declaration in renter_declarations(message):
        if declaration.status != DeclarationStatus.NONACTUAL:
            actor = declaration.actor if declaration.status == DeclarationStatus.AFFIRMED else None
    assert actor == case['expected_actor']
    assert quoted_cooking_minimum(message) == case['expected_cooking_minimum']
    if case['expected_cooking_minimum'] is None:
        with pytest.raises(RentalNeedArgumentError, match='COOKING_MINIMUM_REQUIRES_CURRENT_LITERAL'):
            RentalNeedChanges(cooking_minimum='normal').to_action(message)
        return
    index = next(index for index, clause in enumerate(source_clauses(message))
        if any(word in clause for word in ('正常做饭', '小煮')))
    payload = {'action': 'tools', 'calls': [{'tool': 'preferences.propose', 'cooking_required': True,
        'cooking_minimum': case['expected_cooking_minimum'], 'evidence_clauses': {'cooking_minimum': index}}]}
    step = json_step(SimpleNamespace(value=ConversationWireStep.model_validate(payload)), message=message)
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id='object-composition')
    tools.execute(step.calls[0])
    state = PreferenceState.model_validate_json(tools.state.model_dump_json())
    assert effective_cooking_minimum(state) == case['expected_cooking_minimum']
    value = next(value for value in state.values if value.field.value == 'cooking.required')
    assert message[slice(*value.evidence_span)] == value.evidence_text
    assert value.evidence_text.startswith(message[:message.index('：') + 1])
    assert next(fact for fact in project_user_choices((message,)) if fact.topic == 'cooking').quote == value.evidence_text


def test_information_item_quantity_is_not_household_occupancy_evidence():
    case = next(case for case in GOLD['cases'] if case['id'] == 'H02')
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=case['message'], message_id='not-household-count')
    with pytest.raises(ValueError):
        call = RentalNeedChanges(occupants=2, evidence_clauses={'occupants': 0}).to_action(case['message'])
        tools.execute(call)
    assert not tools.state.values

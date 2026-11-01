"""Prospective independent expectations, frozen before the room implementation."""
import json
from dataclasses import replace
from pathlib import Path

import pytest

from api.domain.preferences import (
    PreferencePatch,
    PreferenceState,
    apply_preference_patch,
)
from api.domain.renter_actor import bind_renter_actor_context

CASES = json.loads((Path(__file__).parent / 'fixtures/room_boolean_semantic_gold.json').read_text())['cases']
ASSERTIONS = [(case, proposal) for case in CASES for proposal in case['proposals']]


@pytest.mark.parametrize('case,proposal', ASSERTIONS, ids=[f"{c['id']}-{i}" for i,(c,p) in enumerate(ASSERTIONS)])
def test_frozen_signed_room_proof(case, proposal):
    message = case['message']
    identity = {'owner_id': 'owner', 'task_id': 'task', 'epoch': 0, 'message_id': 'current'}
    context = bind_renter_actor_context(reports=(*case['owned_reports_before_current'], message),
        current_message=message, owned_context=identity)
    fixture = case['actor_fixture']
    if fixture.startswith('wrong_'):
        key = {'wrong_owner':'owner_id', 'wrong_task':'task_id', 'wrong_epoch':'epoch',
               'wrong_message_hash':'current_message_sha256'}[fixture]
        context = replace(context, **{key: 99 if key == 'epoch' else 'foreign'})
    op = {'op': proposal['operation'], 'field': proposal['field'],
          'source_message_id': 'current', 'evidence_text': proposal['evidence_text']}
    if op['op'] == 'set':
        op.update(value=proposal['value'], strength=proposal['strength'])
    prior = PreferenceState(values=[{'field': field, **value, 'source_message_id':'previous',
        'evidence_text':'previous'} for field, value in case['prior_state'].items()])
    before = prior.model_dump(mode='json')
    patch = PreferencePatch(base_revision=prior.revision, operations=[op])
    kwargs = {'client_message_id':'current', 'user_message':message, 'proposed_profile':None,
        'strict_proposal':True, 'actor_context':context, 'owned_context':identity}
    if proposal['expected_decision'] == 'REJECT':
        with pytest.raises(ValueError):
            apply_preference_patch(prior, patch, **kwargs)
    else:
        result = apply_preference_patch(prior, patch, **kwargs).state
        found = [v for v in result.values if v.field.value == proposal['field']]
        if op['op'] == 'remove':
            assert not found
        else:
            assert found[0].value == proposal['value']
            assert message[slice(*found[0].evidence_span)] == found[0].evidence_text
    assert prior.model_dump(mode='json') == before

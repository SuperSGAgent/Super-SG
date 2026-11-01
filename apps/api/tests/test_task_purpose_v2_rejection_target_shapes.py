"""Rejected malformed declarations keep unknown work, not values or exceptions."""
import json
from types import SimpleNamespace

import pytest

from api.domain.rental_update_obligation import (
    CurrentUpdateObligation,
    UpdateTarget,
    action_targets,
    rejected_targets,
)
from api.services.conversation_transport import rejected_understanding_targets

UNKNOWN = UpdateTarget(field='unknown', action='unknown')


@pytest.mark.parametrize('collection,field', [('operations', []), ('acknowledgements', {})])
def test_unhashable_declared_field_remains_unknown_not_typeerror(collection, field):
    raw = {'tool': 'preferences.propose', collection: [{'f': field}]}
    assert action_targets(raw) == (UNKNOWN,)
    assert CurrentUpdateObligation(source_message_id='current').reject(action_targets(raw)).unresolved == (UNKNOWN,)


def test_mixed_invalid_json_field_shapes_never_convert_to_field_names_or_lose_valid_targets():
    raw = {'operations': [{'f': [], 'v': 'not adopted'}, {'f': {}}, {'f': None}, {'f': 1}, {'f': True},
        {'f': 'budget.max_monthly_sgd', 'o': 'set', 'v': {'not': 'a budget'}}],
        'acknowledgements': [{'f': ['household.occupants']}, {'f': False}, {'f': 'household.occupants'}],
        'clear_fields': [[], {}, None, 'cooking_minimum']}
    got = set(action_targets(json.loads(json.dumps(raw))))
    assert UNKNOWN in got
    assert UpdateTarget(field='budget.max_monthly_sgd', action='set') in got
    assert UpdateTarget(field='household.occupants', action='acknowledge') in got
    assert UpdateTarget(field='cooking.required', action='remove') in got
    assert all(item.field in {'unknown', 'budget.max_monthly_sgd', 'household.occupants', 'cooking.required'} for item in got)
    assert 'not adopted' not in json.dumps([item.model_dump() for item in got])


def test_valid_set_remove_ack_are_names_only_and_unchanged():
    raw = {'operations': [{'f': 'budget.max_monthly_sgd', 'v': {'invalid': 'value deliberately unread'}},
        {'f': 'cooking.required', 'o': 'remove'}], 'acknowledgements': [{'f': 'household.occupants'}]}
    assert set(action_targets(raw)) == {
        UpdateTarget(field='budget.max_monthly_sgd', action='set'),
        UpdateTarget(field='cooking.required', action='remove'),
        UpdateTarget(field='household.occupants', action='acknowledge')}


@pytest.mark.parametrize('mode', ['public', 'native_v1', 'structured_v2', 'native_v2'])
def test_same_extractor_is_safe_through_all_existing_visible_rejection_envelopes(mode):
    changes = {'operations': [{'f': []}], 'acknowledgements': [{'f': {}}], 'budget_ceiling_sgd': 'invalid-value'}
    if mode == 'public':
        raw = {'calls': [{'tool': 'preferences.propose', **changes}]}
    elif mode == 'native_v1':
        raw = {'tool_calls': [{'function': {'name': 'update_requirements', 'arguments': json.dumps(changes)}}]}
    elif mode == 'structured_v2':
        raw = {'changes': changes}
    else:
        raw = {'tool_calls': [{'function': {'name': 'understand_task', 'arguments': json.dumps({'changes': changes})}}]}
    observed = SimpleNamespace(content=json.dumps(raw))
    reader = rejected_understanding_targets if mode.endswith('v2') else rejected_targets
    assert set(reader(observed)) == {UNKNOWN, UpdateTarget(field='budget.max_monthly_sgd', action='set')}
    assert 'invalid-value' not in json.dumps([item.model_dump() for item in reader(observed)])

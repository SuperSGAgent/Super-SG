"""Lossless first-wire reduction; never a budget or semantic relaxation."""
from copy import deepcopy

import pytest
from test_schema_factorization_cost_conservation import size

from api.llm.schema_annotations import validation_schema
from api.llm.schema_factorization import expand_factored_schema, factor_schema
from api.services import conversation_transport


@pytest.mark.parametrize('rule,count', [
    ({'type': 'string', 'minLength': 1, 'maxLength': 80}, 8),
    ({'type': 'string', 'description': '名称保持原文'}, 9),
])
def test_profitable_small_subtrees_use_actual_utf8_reference_cost(rule, count):
    schema = {'type': 'object', 'properties': {str(i): deepcopy(rule) for i in range(count)}}
    original = deepcopy(schema)
    wire = factor_schema(schema)
    assert size(wire) < size(original)
    assert set(wire['properties']['0']) == {'$ref'}
    assert expand_factored_schema(wire) == original == schema
    assert factor_schema(wire) == wire


@pytest.mark.parametrize('reference', [
    '#/$defs/Old/properties/x', '#/$defs/Old/unknown', '#/properties/first',
    '#/$defs/Missing', '#/$defs/Old~2', '#/$defs/Old%2fproperties%2fx',
])
def test_hoisting_cannot_invalidate_deep_unknown_or_noncanonical_pointers(reference):
    rule = {'type': 'object', 'properties': {
        'x': {'type': 'string', 'description': '保留来源与条件。' * 50}}, 'required': ['x']}
    schema = {'type': 'object', '$defs': {'Old': deepcopy(rule)}, 'properties': {
        'first': deepcopy(rule), 'second': deepcopy(rule), 'existing': {'$ref': reference}}}
    # Even exact inverse equality does not prove a pointer survives hoisting.
    assert factor_schema(schema) == schema


def test_escaped_root_definition_name_still_has_safe_identity():
    rule = {'type': 'string', 'description': '保留完整来源。' * 50}
    schema = {'$defs': {'A/B~C': deepcopy(rule)}, 'properties': {
        'first': deepcopy(rule), 'second': deepcopy(rule),
        'existing': {'$ref': '#/$defs/A~1B~0C'}}}
    wire = factor_schema(schema)
    assert size(wire) < size(schema)
    assert wire['properties']['existing'] == schema['properties']['existing']
    assert 'A/B~C' in wire['$defs']
    assert expand_factored_schema(wire) == schema


def test_unprofitable_subtrees_do_not_grow_schema():
    schema = {'properties': {str(i): {'type': 'string'} for i in range(3)}}
    assert factor_schema(schema) == schema


@pytest.mark.parametrize('prefix', ['_w_', '_wire_shared_'])
def test_compact_and_previous_reference_names_have_lossless_inverse_and_collision_guard(prefix):
    original = {'type': 'object', 'properties': {
        'first': {'type': 'string', 'maxLength': 80},
        'second': {'type': 'string', 'maxLength': 80}}}
    name = prefix + '0'
    factored = {'type': 'object', 'properties': {
        key: {'$ref': '#/$defs/' + name} for key in original['properties']},
        '$defs': {name: original['properties']['first']}}
    assert expand_factored_schema(factored) == original
    assert factor_schema(factored) == factored


@pytest.mark.parametrize('name', [
    'TaskConversationWireStep', 'TaskLegacyConversationWireStep', 'TaskFinalAnswer',
    'TaskUnderstandingV2', 'TaskLegacyUnderstandingV2', 'TaskFinalAnswerV2',
])
def test_all_conversation_wire_models_keep_exact_full_validation_schema(name):
    model = getattr(conversation_transport, name)
    server = model.model_json_schema()
    original = deepcopy(server)
    full = validation_schema(server)
    wire = factor_schema(full)
    assert expand_factored_schema(wire) == full
    assert size(wire) <= size(full)
    assert model.model_json_schema() == original == server
    assert factor_schema(wire) == wire
    # Every pre-existing named def/discriminator/description survives inverse.
    assert set(full.get('$defs', {})) <= set(wire.get('$defs', {}))


@pytest.mark.parametrize('allow_commute', [False, True])
def test_small_shared_bodies_reduce_real_first_understanding_schema(allow_commute):
    model = conversation_transport.TaskUnderstandingV2 if allow_commute else conversation_transport.TaskLegacyUnderstandingV2
    full = validation_schema(model.model_json_schema())
    wire = factor_schema(full)
    # Immutable C39 measurements, not claims of universal capacity/headroom.
    old_size = 25576 if allow_commute else 24227
    assert size(wire) <= old_size - 203
    assert expand_factored_schema(wire) == full

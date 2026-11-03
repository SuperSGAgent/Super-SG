"""Exact standard-schema factoring avoids double charging one definition body."""
import json
from copy import deepcopy

import pytest

from api.llm.schema_factorization import expand_factored_schema, factor_schema


def repeated_schema():
    rule = {'type': 'string', 'minLength': 2, 'maxLength': 80,
        'description': '广告来源原文、人数与租期条件必须保持不变。' * 10}
    return {'type': 'object', 'properties': {'first': deepcopy(rule), 'second': deepcopy(rule)},
        'required': ['first', 'second'], 'additionalProperties': False}


def size(value):
    return len(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode())


def test_two_utf8_schema_occurrences_pay_definition_body_once_not_twice():
    schema = repeated_schema()
    before = deepcopy(schema)
    wire = factor_schema(schema)
    assert size(wire) < size(schema)
    assert wire['properties']['first'] == wire['properties']['second']
    assert set(wire['properties']['first']) == {'$ref'}
    assert expand_factored_schema(wire) == before and schema == before
    assert factor_schema(wire) == wire


@pytest.mark.parametrize('keyword,value', [('$id', 'https://fixture.invalid/schema'),
    ('$anchor', 'origin'), ('$dynamicAnchor', 'origin'), ('$dynamicRef', '#origin'),
    ('$recursiveRef', '#'), ('$ref', 'https://fixture.invalid/other'), ('$ref', '#origin')])
def test_cost_fix_never_rewrites_unsafe_reference_scopes(keyword, value):
    schema = repeated_schema()
    schema['properties']['foreign'] = {keyword: value}
    assert factor_schema(schema) == schema


def test_cost_fix_retains_existing_refs_reserved_names_and_literal_schema_like_data():
    schema = repeated_schema()
    literal = {'$ref': '#/$defs/_wire_shared_0', '$anchor': 'literal-not-schema',
        'description': '不得丢失的原文', 'properties': {'first': {'minimum': 999}}}
    schema['properties']['literal'] = {'const': literal, 'enum': [literal],
        'discriminator': {'propertyName': 'first', 'mapping': {'literal': '#/$defs/old'}}}
    schema['properties']['existing'] = {'$ref': '#/$defs/old'}
    schema['$defs'] = {'old': {'type': 'integer', 'minimum': 7}}
    before = deepcopy(schema)
    wire = factor_schema(schema)
    assert size(wire) < size(schema)
    assert wire['properties']['literal'] == schema['properties']['literal']
    assert wire['properties']['existing'] == schema['properties']['existing']
    assert wire['$defs']['old'] == schema['$defs']['old']
    assert expand_factored_schema(wire) == before and schema == before
    schema['$defs']['_wire_shared_reserved'] = {'const': 'reserved user schema'}
    assert factor_schema(schema) == schema

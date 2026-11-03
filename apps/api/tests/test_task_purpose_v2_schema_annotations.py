"""Wire annotations are removable; business property names and validators are not."""
from copy import deepcopy

import pytest
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from api.llm.schema_factorization import factor_schema


def project(schema):
    from api.llm.schema_annotations import validation_schema
    return validation_schema(schema)


def test_schema_nodes_not_property_names_or_literal_data_are_projected():
    literal = {'title': 'literal', 'default': {'examples': ['literal']}}
    schema = {'title': 'Root', 'default': {}, 'examples': [{}], 'description': 'Keep exact purpose',
        'type': 'object', 'required': ['title'],
        'properties': {'title': {'title': 'Title', 'type': 'string', 'minLength': 2},
            'default': {'type': 'integer', 'default': 4, 'minimum': 1},
            'examples': {'type': ['string', 'null'], 'examples': ['x']}},
        '$defs': {'title': {'title': 'Definition', 'type': 'string'}},
        'patternProperties': {'default': {'title': 'Pattern', 'type': 'boolean'}},
        'dependentSchemas': {'examples': {'title': 'Dependent', 'required': ['title']}},
        'anyOf': [{'title': 'Union', '$ref': '#/$defs/title'}, {'type': 'null'}],
        'enum': [literal], 'const': literal, 'discriminator': literal,
        'x-arbitrary-data': literal}
    saved = deepcopy(schema)
    result = project(schema)
    assert schema == saved and result is not schema
    assert not {'title', 'default', 'examples'} & result.keys()
    assert set(result['properties']) == {'title', 'default', 'examples'}
    assert result['properties']['title'] == {'type': 'string', 'minLength': 2}
    assert result['properties']['default'] == {'type': 'integer', 'minimum': 1}
    assert result['properties']['examples'] == {'type': ['string', 'null']}
    assert result['$defs'] == {'title': {'type': 'string'}}
    assert result['patternProperties'] == {'default': {'type': 'boolean'}}
    assert result['dependentSchemas'] == {'examples': {'required': ['title']}}
    for key in ('description', 'required', 'enum', 'const', 'discriminator', 'x-arbitrary-data'):
        assert result[key] == saved[key]
    assert result['anyOf'] == [{'$ref': '#/$defs/title'}, {'type': 'null'}]
    assert project(result) == result
    result['const']['default']['examples'].append('changed-copy')
    assert schema == saved


@pytest.mark.parametrize('keyword', [
    'items', 'contains', 'additionalProperties', 'unevaluatedProperties',
    'propertyNames', 'not', 'if', 'then', 'else', 'contentSchema',
])
def test_single_schema_keywords_only(keyword):
    assert project({keyword: {'title': 'Annotation', 'type': 'string'}}) == {keyword: {'type': 'string'}}
    assert project({keyword: False}) == {keyword: False}


def test_legacy_schema_collections_and_dependency_names_are_not_metadata():
    schema = {'definitions': {'examples': {'default': 'a', 'type': 'string'}},
        'items': [{'title': 'Item', 'type': 'integer'}],
        'prefixItems': [{'title': 'Prefix', 'minimum': 1}],
        'dependencies': {'title': ['default'], 'examples': {'title': 'Schema', 'required': ['default']}}}
    assert project(schema) == {'definitions': {'examples': {'type': 'string'}},
        'items': [{'type': 'integer'}], 'prefixItems': [{'minimum': 1}],
        'dependencies': {'title': ['default'], 'examples': {'required': ['default']}}}


def test_server_validation_defaults_strictness_and_wire_constraints_stay_unchanged():
    class Payload(BaseModel):
        model_config = ConfigDict(extra='forbid', strict=True)
        title: str = Field(min_length=2, description='Exact user purpose')
        default: int = Field(default=4, ge=1, le=8)
        examples: str | None = None
    full = Payload.model_json_schema()
    projected = project(full)
    assert Payload.model_json_schema() == full
    assert Payload.model_validate({'title': 'ok'}).default == 4
    assert projected['properties']['title']['description'] == 'Exact user purpose'
    assert projected['properties']['default']['minimum'] == 1
    assert projected['properties']['default']['maximum'] == 8
    assert projected['properties']['examples']['anyOf'] == full['properties']['examples']['anyOf']
    for value in ({'title': 'x'}, {'title': 'ok', 'default': '4'}, {'title': 'ok', 'default': 9},
            {'title': 'ok', 'extra': True}):
        with pytest.raises(ValidationError):
            Payload.model_validate(value)


@pytest.mark.parametrize('allow_commute', [False, True])
def test_native_v2_uses_identical_projected_full_model_schema_as_nonnative(allow_commute):
    from api.services.conversation_transport import (
        TASK_CONTEXT_VERSION_V2,
        TaskLegacyUnderstandingV2,
        TaskUnderstandingV2,
        native_tool_specs,
    )
    model = TaskUnderstandingV2 if allow_commute else TaskLegacyUnderstandingV2
    full = model.model_json_schema()
    wire = native_tool_specs(allow_commute=allow_commute, task_context=TASK_CONTEXT_VERSION_V2)
    assert len(wire) == 1
    assert wire[0]['function']['parameters'] == factor_schema(project(full))
    assert model.model_json_schema() == full
    assert project(project(full)) == project(full)


def test_native_final_projects_after_dynamic_grounding_and_preserves_v1_wire():
    from api.services.conversation_transport import (
        TASK_CONTEXT_VERSION,
        TASK_CONTEXT_VERSION_V2,
        TaskPresentationV2,
        grounding_schema,
        native_tool_specs,
    )
    full = grounding_schema(TaskPresentationV2, sources=(), listing_ids=())
    assert native_tool_specs(final_only=True, task_context=TASK_CONTEXT_VERSION_V2)[0]['function']['parameters'] == factor_schema(project(full))
    v1 = native_tool_specs(task_context=TASK_CONTEXT_VERSION)
    # Projection is v2-only: old wire still carries full server annotations.
    assert any('title' in tool['function']['parameters'] for tool in v1)

"""Mechanical wire projection; the complete server model remains authoritative."""
from copy import deepcopy

_SCHEMA_MAPS = frozenset({'properties', 'patternProperties', '$defs', 'definitions', 'dependentSchemas'})
_SCHEMA_ARRAYS = frozenset({'allOf', 'anyOf', 'oneOf', 'prefixItems'})
_SINGLE_SCHEMAS = frozenset({'additionalProperties', 'unevaluatedProperties', 'additionalItems',
    'unevaluatedItems', 'contains', 'propertyNames', 'not', 'if', 'then', 'else', 'contentSchema'})


def validation_schema(schema: dict) -> dict:
    """Drop title/default/examples at schema nodes, never data or map keys.

    JSON Schema annotation removal does not change required/nullable/constraint
    semantics. Values in enum/const/discriminator/extensions are literal data,
    not schema nodes. Deep-copying also protects those untouched nested values.
    """
    if not isinstance(schema, dict):
        raise TypeError('validation_schema requires a schema dictionary')
    result = deepcopy(schema)

    def visit(node):
        if not isinstance(node, dict):
            return  # Boolean schemas are preserved verbatim.
        for annotation in ('title', 'default', 'examples'):
            node.pop(annotation, None)
        for keyword in _SCHEMA_MAPS:
            children = node.get(keyword)
            if isinstance(children, dict):
                for child in children.values():
                    visit(child)
        for keyword in _SCHEMA_ARRAYS:
            children = node.get(keyword)
            if isinstance(children, list):
                for child in children:
                    visit(child)
        for keyword in _SINGLE_SCHEMAS:
            visit(node.get(keyword))
        items = node.get('items')
        if isinstance(items, list):  # Older tuple-schema vocabulary.
            for child in items:
                visit(child)
        else:
            visit(items)
        # Legacy dependencies mixes property-name arrays and schema values.
        dependencies = node.get('dependencies')
        if isinstance(dependencies, dict):
            for child in dependencies.values():
                if isinstance(child, dict):
                    visit(child)

    visit(result)
    return result

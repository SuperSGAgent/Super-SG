"""Standard local JSON Schema factoring, never a model reference language.

Only exact repeated schema objects are hoisted. Descriptions, nullable/required
semantics and literal enum/const payloads are untouched. Full server models stay
unchanged; the inverse is used to verify each projection before serving it.
"""
import json
from collections import Counter
from copy import deepcopy

from api.llm.schema_annotations import _SCHEMA_ARRAYS, _SCHEMA_MAPS, _SINGLE_SCHEMAS

_PREFIX = "_w_"
_RESERVED_PREFIXES = (_PREFIX, "_wire_shared_")


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _children(node):
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        if key in _SCHEMA_MAPS and isinstance(value, dict):
            yield from ((value, name, child) for name, child in value.items())
        elif key in _SCHEMA_ARRAYS and isinstance(value, list) or key == "items" and isinstance(value, list):
            yield from ((value, index, child) for index, child in enumerate(value))
        elif key in _SINGLE_SCHEMAS or key == "items":
            yield node, key, value
        elif key == "dependencies" and isinstance(value, dict):
            yield from ((value, name, child) for name, child in value.items() if isinstance(child, dict))


def _nodes(node):
    if isinstance(node, dict):
        yield node
        for _, _, child in _children(node):
            yield from _nodes(child)


def expand_factored_schema(schema):
    """Inverse for this compiler's reserved local defs; no external resolution."""
    result = deepcopy(schema)
    definitions = result.get("$defs", {})
    shared = {name: child for name, child in definitions.items() if name.startswith(_RESERVED_PREFIXES)}
    def expand(node, trail=()):
        if not isinstance(node, dict):
            return node
        if set(node) == {"$ref"} and isinstance(node["$ref"], str):
            name = node["$ref"].removeprefix("#/$defs/")
            if node["$ref"] == "#/$defs/" + name and name in shared:
                if name in trail:
                    raise ValueError("SCHEMA.FACTOR_CYCLE")
                return expand(deepcopy(shared[name]), (*trail, name))
        for container, key, child in list(_children(node)):
            container[key] = expand(child, trail)
        return node
    result = expand(result)
    if shared:
        result["$defs"] = {name: child for name, child in result["$defs"].items() if name not in shared}
        if not result["$defs"]:
            result.pop("$defs")
    return result


def factor_schema(schema):
    """Smaller exact-subtree local-$defs form, or an unchanged deep copy.

    Base URIs/anchors/dynamic refs and reserved-name collisions are deliberately
    not rewritten. Enum/const/discriminator contents are not schema traversal.
    """
    original = deepcopy(schema)
    if not isinstance(original, dict):
        raise TypeError("factor_schema requires a schema dictionary")
    if any(name.startswith(_RESERVED_PREFIXES) for name in original.get("$defs", {})):
        return original
    # Hoisting preserves a named definition, but not paths into its old body.
    # A structural inverse alone cannot prove those deep pointers still resolve.
    # Only canonical pointers to existing root definitions have stable identity.
    root_refs = {"#/$defs/" + name.replace("~", "~0").replace("/", "~1")
        for name in original.get("$defs", {})}
    if any(set(node) & {"$id", "$anchor", "$dynamicAnchor", "$dynamicRef", "$recursiveRef"}
            or "$ref" in node and (not isinstance(node["$ref"], str)
                or node["$ref"] not in root_refs) for node in _nodes(original)):
        return original
    result = deepcopy(original)
    for index in range(32):
        counts = Counter(_encoded(node) for node in _nodes(result)
            if node is not result and node and "$ref" not in node)
        name = _PREFIX + str(index)
        reference_cost = len(_encoded({"$ref": "#/$defs/" + name}).encode())
        definition_key_cost = len(_encoded(name).encode()) + 2
        # Rank using actual UTF8 ref/key costs, including short repeated bodies.
        # The complete trial below remains authoritative (including $defs cost).
        candidates = sorted(((count-1)*len(text.encode())-count*reference_cost-definition_key_cost, text)
            for text, count in counts.items() if count > 1)
        if not candidates or candidates[-1][0] <= 0:
            break
        _, target = candidates[-1]
        trial = deepcopy(result)
        def replace(node, target=target, name=name):
            if not isinstance(node, dict):
                return
            for container, key, child in list(_children(node)):
                if isinstance(child, dict) and _encoded(child) == target:
                    container[key] = {"$ref": "#/$defs/" + name}
                else:
                    replace(child)
        replace(trial)
        trial.setdefault("$defs", {})[name] = json.loads(target)
        if len(_encoded(trial).encode()) >= len(_encoded(result).encode()):
            break
        result = trial
    if expand_factored_schema(result) != original:
        raise ValueError("SCHEMA.FACTOR_ROUNDTRIP_MISMATCH")
    return result

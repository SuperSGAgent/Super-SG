"""Provider strict-schema subset; application Pydantic validation still runs.

Reference: https://developers.openai.com/api/docs/guides/structured-outputs
Only disjoint, literal-discriminated oneOf unions can become anyOf. No arbitrary
constraint is silently removed; numeric Decimal wire forms use their existing
number branch instead of a provider-specific decimal-string regexp.
"""

from copy import deepcopy


def strict_schema(schema):
    original = deepcopy(schema)
    definitions = original.get("$defs", {})

    def visit(value):
        if isinstance(value, list):
            return [visit(item) for item in value]
        if not isinstance(value, dict):
            return value
        value = deepcopy(value)
        if "oneOf" in value:
            discriminator = value.get("discriminator", {}).get("propertyName")
            tags = []
            for option in value["oneOf"]:
                target = definitions.get(option.get("$ref", "").removeprefix("#/$defs/"), option)
                tag = target.get("properties", {}).get(discriminator, {}).get("const")
                if tag is None:
                    raise ValueError("SCHEMA.NON_DISJOINT_ONE_OF")
                tags.append(tag)
            if len(set(tags)) != len(tags) or "anyOf" in value:
                raise ValueError("SCHEMA.NON_DISJOINT_ONE_OF")
            value["anyOf"] = value.pop("oneOf")
        if "anyOf" in value and any(item.get("type") in {"number", "integer"} for item in value["anyOf"]):
            value["anyOf"] = [item for item in value["anyOf"] if not (
                item.get("type") == "string" and "pattern" in item)]
        for key in ("title", "default", "discriminator"):
            value.pop(key, None)
        # Recurse through schemas, not business property names such as title.
        for key in ("properties", "$defs", "patternProperties"):
            if key in value:
                value[key] = {name: visit(child) for name, child in value[key].items()}
        for key in ("items", "additionalProperties"):
            if isinstance(value.get(key), dict):
                value[key] = visit(value[key])
        for key in ("anyOf", "allOf", "oneOf", "prefixItems"):
            if key in value:
                value[key] = [visit(child) for child in value[key]]
        if value.get("type") == "object" or "properties" in value:
            if value.get("additionalProperties") not in (None, False):
                raise ValueError("SCHEMA.UNBOUNDED_PROPERTIES_NOT_SUPPORTED")
            value["additionalProperties"] = False
            value["required"] = list(value.get("properties", {}))
        return value

    return visit(original)

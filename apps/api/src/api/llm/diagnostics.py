"""Bounded validation diagnostics without provider output or user data."""

from pydantic import BaseModel, ValidationError


def validation_issues(
    error: ValidationError, model: type[BaseModel]
) -> tuple[dict[str, str], ...]:
    names: set[str] = set()

    def visit(node: object) -> None:
        if isinstance(node, dict):
            names.update(node.get("properties", {}))
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    schema = model.model_json_schema()
    visit(schema)
    preference_fields = set(
        schema.get("$defs", {}).get("PreferenceField", {}).get("enum", [])
    )
    value_reasons = {
        "Value error, budget must be numeric": "budget_not_numeric",
        "Value error, budget is outside supported bounds": "budget_out_of_bounds",
        "Value error, count must be an integer": "count_not_integer",
        "Value error, count is outside supported bounds": "count_out_of_bounds",
        "Value error, preference value must be text": "text_required",
        "Value error, unsupported rental mode": "invalid_rental_mode",
        "Value error, unsupported priority": "invalid_priority",
        "Value error, unsupported property type": "invalid_property_type",
        "Value error, set requires strength": "missing_strength",
        "Value error, tools requires calls, not an unexecuted answer": "tools_step_must_omit_reply",
        "Value error, answer requires prose and no tool calls": "answer_requires_reply_without_calls",
    }
    result = []
    for item in error.errors(
        include_url=False, include_context=False, include_input=True
    )[:8]:
        # Unknown/extra property names can themselves contain sensitive input.
        path = (
            ".".join(
                str(part)
                if isinstance(part, int) and 0 <= part <= 9999
                else part
                if isinstance(part, str) and part in names
                else "[unknown]"
                for part in item["loc"][:8]
            )
            or "$"
        )
        kind = item["type"]
        if kind == "json_invalid":
            reason = "invalid_json"
        elif kind == "missing":
            reason = "missing_field"
        elif kind == "extra_forbidden":
            reason = "extra_field"
        elif kind.endswith(("_type", "_parsing")):
            reason = "invalid_type"
        else:
            reason = "invalid_value"
        reason = value_reasons.get(item["msg"], reason)
        issue = {"path": path, "reason": reason}
        raw = item.get("input")
        field = raw.get("field") if isinstance(raw, dict) else None
        if isinstance(field, str) and field in preference_fields:
            issue["field"] = field
        result.append(issue)
    return tuple(result)

"""Actual integration capabilities, independent of inventory availability.

The configured OneMap adapter supports depart_at only. This is NOT a claim
about every OneMap product or an authorization to send undocumented parameters.
"""
from api.domain.preferences import PreferenceField as F


def route_capabilities(state, *, admitted=True):
    values = {v.field: v.value for v in state.values}
    reason = None
    if not admitted:
        reason = "ROUTE.NOT_ADMITTED"
    elif values.get(F.COMMUTE_MODE, "public_transport") not in {"public_transport", "walk"}:
        reason = "ROUTE.MODE_UNSUPPORTED"
    elif values.get(F.COMMUTE_TIME_SEMANTICS, "depart_at") != "depart_at":
        reason = "ROUTE.ARRIVAL_TIME_UNSUPPORTED"
    elif values.get(F.COMMUTE_TIME_WINDOW, {}).get("end"):
        reason = "ROUTE.TIME_RANGE_UNSUPPORTED"
    elif F.COMMUTE_TIME_WINDOW in values and F.COMMUTE_RECURRING_SCHEDULE in values:
        reason = "ROUTE.CONFLICTING_TIME_REPRESENTATIONS"
    return {"provider": "onemap", "admitted": admitted,
            "supported_modes": ["public_transport", "walk"],
            "supported_time_semantics": ["depart_at"],
            "requested_scenario_supported": reason is None, "unsupported_reason": reason,
            "recurring_schedule": values.get(F.COMMUTE_RECURRING_SCHEDULE),
            "instruction": "Unsupported arrival/time/mode is not no inventory. Explicitly explain the capability gap, retain the user requirement, and never replace it with default departure or fabricated arrival calculations."}

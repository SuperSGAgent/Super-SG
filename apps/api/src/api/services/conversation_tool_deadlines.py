"""Bounded read failure is not a rental state/revision conflict.

Discard an expired route result before it can become model/answer evidence. The
workflow still enforces its overall deadline and lease at the normal boundaries.
"""
from datetime import UTC, datetime


def bounded_route_result(run, tool, result, *, now=None):
    now = now or datetime.now(UTC)
    if (tool.tool_name != "commute.check"
            or tool.started_at is None or run.deadline_at <= now
            or tool.status != "running"
            or (now - tool.started_at).total_seconds() * 1000 <= tool.timeout_ms):
        return result
    return {
        "status": "failed", "code": "TOOL.EXECUTION_TIMEOUT",
        "instruction": "This route tool exceeded its deadline; its late result is discarded. "
            "No travel time or route success is available from this attempt. Preserve valid "
            "user needs and explain the missing measurement naturally; do not call this a "
            "revision conflict or no suitable inventory. Do not repeat the same route this turn.",
    }

"""Bounded read failure is not a rental state/revision conflict.

Discard an expired route result before it can become model/answer evidence. The
workflow still enforces its overall deadline and lease at the normal boundaries.
"""
from datetime import UTC, datetime


def bounded_route_result(run, tool, result, *, now=None):
    now = now or datetime.now(UTC)
    if (tool.tool_name not in {"commute.check", "listings.detail", "listings.search", "places.lookup", "journey.plan", "commute.compare"}
            or tool.started_at is None or run.deadline_at <= now
            or tool.status != "running"
            or (now - tool.started_at).total_seconds() * 1000 <= tool.timeout_ms):
        return result
    return {
        "status": "failed", "code": "TOOL.EXECUTION_TIMEOUT",
        "instruction": "This read tool exceeded its deadline; its late result is discarded. "
            "No facts from this attempt may be cited. Preserve valid user needs and earlier "
            "accepted evidence. Explain the unavailable read naturally, not a revision "
            "conflict or proof of no suitable inventory. Do not repeat this read this turn.",
    }

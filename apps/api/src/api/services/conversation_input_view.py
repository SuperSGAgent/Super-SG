"""Model-only compaction: retain source data and execution history server-side."""
from copy import deepcopy


def input_context_view(payload):
    out = deepcopy(payload)
    # Coverage UUID sets are controller bookkeeping, not additional user needs.
    out.pop("comparison_history", None)
    out.pop("discovery_history", None)
    out.pop("recent_dialogue", None)
    return out


def first_timeout_retry_allowed(*, step, code, has_generation, tools_used,
                                calls_used, max_calls, seconds_remaining):
    # At most the first transport timeout, and still leave an answer call.
    # No proposal/tool was executed and no successful measurements are replayed.
    return (step == 0 and code == "LLM.TIMEOUT" and not has_generation
        and tools_used == 0 and calls_used + 1 < max_calls
        and seconds_remaining >= 24)

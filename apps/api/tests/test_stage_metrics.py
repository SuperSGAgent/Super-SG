"""Failed operations and correction loops must remain visible in timing evidence."""

import pytest

from api.platform.metrics import timed


def test_failed_span_keeps_duration_and_raises_without_reinterpreting_error():
    phases = []
    with pytest.raises(ValueError, match="source changed"), timed(phases, "tool", tool="read"):
        raise ValueError("source changed")
    assert phases[0]["status"] == "failed" and phases[0]["duration_ms"] >= 0
    assert phases[0]["tool"] == "read"

"""Monotonic operation spans; diagnostics never authorize business decisions."""
from contextlib import contextmanager
from time import perf_counter


@contextmanager
def timed(phases, phase, **metadata):
    started = perf_counter()
    status = "succeeded"
    try:
        yield
    except BaseException:
        status = "failed"
        raise
    finally:
        phases.append({"phase": phase, "duration_ms": round((perf_counter() - started) * 1000, 3),
                       "status": status, **metadata})

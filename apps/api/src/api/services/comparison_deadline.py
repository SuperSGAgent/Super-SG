"""Caller-owned synchronous read deadline; no extra time or hidden worker.

Compare and qualified Search share this ephemeral budget/pool/transport scope.
HTTP is sequential and explicitly cancellable; Search checks bounded CPU chunks.
Terminal cleanup and all possible parser operations are not universally proven
hard-wall bounded; do not claim an SLA from admission or a fake-clock test.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

from api.commute.providers import RouteProviderError


class ComparisonStopped(RouteProviderError):
    retryable = False
    code = "ROUTE.COMPARISON_DEADLINE"


class ComparisonWorkStopped(ComparisonStopped):
    code = "ROUTE.COMPARISON_WORK_DEADLINE"


class ComparisonCancelled(ComparisonStopped):
    code = "ROUTE.COMPARISON_CANCELLED"


SETTLEMENT_RESERVE_SECONDS = 1.0


_current = ContextVar("owned_comparison_deadline", default=None)


class ComparisonDeadline:
    def __init__(self, expires_at, *, control=None, clock=monotonic):
        self.expires_at, self.control, self.clock = expires_at, control, clock

    def remaining(self):
        return max(0.0, self.expires_at - self.clock())

    def work_remaining(self):
        # The caller's D never moves. Only new business I/O gives up this final
        # second so durable accounting/claim release can use the original D.
        return max(0.0, self.remaining() - SETTLEMENT_RESERVE_SECONDS)

    def check_work(self, *, control=True):
        self.check(control=control)
        if self.work_remaining() <= 0:
            raise ComparisonWorkStopped

    def check(self, *, control=True):
        if self.remaining() <= 0:
            raise ComparisonStopped
        if control and self.control is not None and not self.control():
            raise ComparisonCancelled
        # Control/fence I/O itself consumed the same allowance.
        if self.remaining() <= 0:
            raise ComparisonStopped


@contextmanager
def comparison_scope(deadline):
    token = _current.set(deadline)
    try:
        yield
    finally:
        _current.reset(token)


def current_deadline():
    return _current.get()


def checkpoint(*, control=True):
    deadline = current_deadline()
    if deadline is not None:
        deadline.check(control=control)


def work_checkpoint(*, control=True):
    deadline = current_deadline()
    if deadline is not None:
        deadline.check_work(control=control)


def request_timeout(original):
    deadline = current_deadline()
    if deadline is None:
        return original
    deadline.check_work()
    return min(original, deadline.work_remaining())


def bound_session(session):
    """Transaction-local wait limits after acquisition; pool wait is separate."""
    deadline = current_deadline()
    if deadline is not None:
        from sqlalchemy import text
        deadline.check(control=False)
        milliseconds = max(1, int(deadline.remaining() * 1000))
        session.execute(text("SELECT set_config('statement_timeout', :ms, true), "
            "set_config('lock_timeout', :ms, true)"), {"ms": str(milliseconds)})
        deadline.check(control=False)


def provider_get(url, *, timeout, **kwargs):
    """Owned scoped reads use cancellable sequential HTTP; unscoped stays exact."""
    import asyncio
    from contextlib import suppress

    import httpx

    deadline = current_deadline()
    if deadline is None:
        return httpx.get(url, timeout=timeout, **kwargs)
    deadline.check_work()

    async def request():
        async with httpx.AsyncClient(timeout=timeout) as client:
            task = asyncio.create_task(client.get(url, **kwargs))
            try:
                async with asyncio.timeout(deadline.work_remaining()):
                    while True:
                        deadline.check_work()
                        done, _ = await asyncio.wait({task}, timeout=min(0.05, deadline.work_remaining()))
                        if done:
                            response = task.result()
                            deadline.check_work()
                            return response
            except TimeoutError:
                raise ComparisonWorkStopped from None
            finally:
                if not task.done():
                    task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
    # A synchronous caller cannot nest asyncio.run; fail closed, never silently
    # replace the deadline path with unbounded sync I/O or an escaping thread.
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(request())
    raise ComparisonStopped("comparison_transport_requires_sync_caller")

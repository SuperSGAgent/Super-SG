"""One supported bounded DBAPI pool, shared by all callers of an engine.

SQLAlchemy owns transaction semantics; psycopg_pool owns physical connections.
The injected deadline policy may shorten a checkout, never enlarge pool capacity.
"""
from threading import RLock

from psycopg import Connection, OperationalError, waiting
from psycopg_pool import ConnectionPool, PoolTimeout
from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool


class DeadlineConnection(Connection):
    """Drive the existing nonblocking DBAPI generator on the calling thread.

    Connection.wait is psycopg's documented extension point. The maintained
    select waiter advances the guard even on an idle socket; no I/O task or
    connection is transferred to a background thread or another owner.
    """
    remaining_seconds = staticmethod(lambda: None)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._return_lock = RLock()
        self._lease_returned = False

    def wait(self, gen, interval=.1):
        remaining = self.remaining_seconds()
        if remaining is None:
            return super().wait(gen, interval=interval)

        def check():
            value = self.remaining_seconds()
            if value is not None and value <= 0:
                raise OperationalError("database operation deadline reached")

        def guarded():
            check()
            try:
                state = next(gen)
                while True:
                    ready = yield state
                    check()
                    state = gen.send(ready)
            except StopIteration as result:
                check()
                return result.value
            finally:
                gen.close()

        try:
            # Unlike a nested asyncio.run, this also works inside the existing
            # HTTP cancellation loop's synchronous control/lease check.
            return waiting.wait_select(guarded(), self.pgconn.socket,
                interval=min(.01, max(.0001, remaining)))
        except BaseException:
            # Close on this same thread, after the query generator stopped.
            # A broken connection must never be returned as healthy evidence.
            try:
                gen.close()
            finally:
                self.pgconn.finish()
            raise

    def close(self):
        # psycopg's ordinary close() returns early for broken connections.
        # SQLAlchemy still owes the pool exactly one return for such a lease.
        with self._return_lock:
            pool = getattr(self, "_pool", None)
            if pool is not None and pool.close_returns:
                if not self._lease_returned:
                    self._lease_returned = True
                    pool.putconn(self)
                return
            super().close()


class EngineConnectionPool:
    def __init__(self, conninfo, *, remaining=None, stopped=None, max_size=15, timeout=30):
        self.conninfo, self.remaining, self.stopped = conninfo, remaining, stopped
        self.max_size, self.timeout = max_size, timeout
        self._pool = None
        self._lock = RLock()
        callback = self.remaining or (lambda: None)
        self.connection_class = type("EngineDeadlineConnection", (DeadlineConnection,),
            {"remaining_seconds": staticmethod(callback)})

    def _current(self):
        with self._lock:
            if self._pool is None:
                self._pool = ConnectionPool(self.conninfo, min_size=0,
                    max_size=self.max_size, timeout=self.timeout, close_returns=True,
                    open=True, check=self._check, name="super-sg-db",
                    connection_class=self.connection_class)
            return self._pool

    def _allowance(self):
        remaining = self.remaining() if self.remaining else None
        return self.timeout if remaining is None else min(self.timeout, max(0, remaining))

    def _check(self, connection):
        # Same purpose as SQLAlchemy pre_ping. A checked-out connection is idle;
        # transaction-local bounds cannot leak into the next application query.
        remaining = self._allowance()
        if remaining <= 0:
            raise PoolTimeout("database checkout deadline reached")
        with connection.transaction():
            remaining = self._allowance()
            if remaining <= 0:
                raise PoolTimeout("database checkout deadline reached")
            connection.execute("SELECT set_config('statement_timeout', %s, true)",
                (str(max(1, int(remaining * 1000))),))
            if self._allowance() <= 0:
                raise PoolTimeout("database checkout deadline reached")
            connection.execute("SELECT 1")

    def connect(self):
        allowance = self._allowance()
        if allowance <= 0:
            if self.stopped:
                self.stopped()
            raise PoolTimeout("database checkout deadline reached")
        pool = self._current()
        try:
            connection = pool.getconn(timeout=min(allowance, self._allowance()))
        except PoolTimeout:
            if self.remaining and self.remaining() is not None and self.stopped:
                self.stopped()
            raise
        # Health checks and checkout itself consumed the same allowance.
        if self._allowance() <= 0:
            pool.putconn(connection)
            if self.stopped:
                self.stopped()
            raise PoolTimeout("database checkout deadline reached")
        with connection._return_lock:
            connection._lease_returned = False
        return connection

    def dispose(self):
        with self._lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            # Close rejects queued callers immediately; it does not wait for
            # already leased connections, which return to their original pool.
            pool.close(timeout=0)


def create_bounded_engine(url, *, remaining=None, stopped=None, max_size=15, timeout=30):
    parsed = make_url(url)
    if parsed.drivername not in {"postgresql+psycopg", "postgresql"}:
        return create_engine(url, pool_pre_ping=True)
    conninfo = parsed.set(drivername="postgresql").render_as_string(hide_password=False)
    owner = EngineConnectionPool(conninfo, remaining=remaining, stopped=stopped,
        max_size=max_size, timeout=timeout)
    engine = create_engine(parsed.set(drivername="postgresql+psycopg"),
        creator=owner.connect, poolclass=NullPool)
    event.listen(engine, "engine_disposed", lambda engine: owner.dispose())
    # Internal lifecycle handle for monitoring/tests, not another pool.
    engine.connection_pool_owner = owner
    return engine

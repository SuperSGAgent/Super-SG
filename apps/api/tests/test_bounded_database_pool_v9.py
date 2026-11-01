"""Actual supported pool deadline/lifecycle, independent of provider traffic."""
import asyncio
import os
from time import monotonic

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from api.persistence.connection_pool import EngineConnectionPool, create_bounded_engine
from api.services.comparison_deadline import (
    ComparisonDeadline,
    ComparisonStopped,
    comparison_scope,
    current_deadline,
)


def remaining():
    deadline = current_deadline()
    return deadline.remaining() if deadline else None


def stopped():
    raise ComparisonStopped("database_checkout_deadline")


def test_default_capacity_and_timeout_are_not_increased():
    owner = EngineConnectionPool("unused", remaining=remaining, stopped=stopped)
    assert owner.max_size == 15 and owner.timeout == 30
    assert owner._allowance() == 30
    with comparison_scope(ComparisonDeadline(monotonic() + .04)):
        assert 0 < owner._allowance() <= .04
    assert owner._allowance() == 30


def test_expired_context_does_not_open_a_pool_or_start_background_connection_work():
    owner = EngineConnectionPool("unused", remaining=remaining, stopped=stopped)
    with comparison_scope(ComparisonDeadline(monotonic() - 1)), pytest.raises(ComparisonStopped):
        owner.connect()
    assert owner._pool is None


@pytest.fixture
def bounded_engine():
    url = os.environ.get("TEST_DATABASE_URL")
    # CI's isolated service uses the database name `postgres`; a substring in
    # its name cannot establish isolation. Never fall back to DATABASE_URL.
    assert url, "An explicitly configured TEST_DATABASE_URL is required"
    engine = create_bounded_engine(url, remaining=remaining, stopped=stopped,
        max_size=1)
    try:
        yield engine
    finally:
        engine.dispose()


def test_native_saturated_checkout_consumes_only_current_remaining_allowance(bounded_engine):
    with bounded_engine.connect() as held:
        assert held.scalar(text("SELECT 1")) == 1
        started = monotonic()
        with comparison_scope(ComparisonDeadline(started + .04)), pytest.raises(ComparisonStopped):
            bounded_engine.connect()
        assert .02 <= monotonic() - started < .3
        assert bounded_engine.connection_pool_owner._pool.get_stats()["pool_size"] == 1
    with bounded_engine.connect() as connection:
        assert connection.scalar(text("SELECT 1")) == 1


def test_native_dispose_closes_original_pool_and_engine_can_be_reused(bounded_engine):
    held = bounded_engine.connect()
    original = bounded_engine.connection_pool_owner._pool
    bounded_engine.dispose()
    assert original.closed
    held.close()
    with bounded_engine.connect() as connection:
        assert connection.scalar(text("SELECT 1")) == 1
    assert bounded_engine.connection_pool_owner._pool is not original


def test_native_dead_connection_is_checked_and_replaced(bounded_engine):
    with bounded_engine.connect() as connection:
        pid = connection.scalar(text("SELECT pg_backend_pid()"))
    control = create_engine(os.environ["TEST_DATABASE_URL"])
    try:
        with control.begin() as connection:
            assert connection.scalar(text("SELECT pg_terminate_backend(:pid)"), {"pid": pid})
        with bounded_engine.connect() as connection:
            assert connection.scalar(text("SELECT pg_backend_pid()")) != pid
            assert connection.scalar(text("SELECT 1")) == 1
    finally:
        control.dispose()


def test_native_healthcheck_timeout_setting_does_not_leak_to_caller(bounded_engine):
    with bounded_engine.connect() as connection:
        before = connection.scalar(text("SHOW statement_timeout"))
    with comparison_scope(ComparisonDeadline(monotonic() + 2)), bounded_engine.connect() as connection:
        assert connection.scalar(text("SHOW statement_timeout")) == before
    assert remaining() is None


def test_native_slow_query_socket_is_closed_and_pool_capacity_is_recovered(bounded_engine):
    with bounded_engine.connect() as connection:
        started = monotonic()
        with comparison_scope(ComparisonDeadline(started + .06)), pytest.raises(OperationalError):
            connection.execute(text("SELECT pg_sleep(1)"))
        assert monotonic() - started < .3
    with bounded_engine.connect() as connection:
        assert connection.scalar(text("SELECT 1")) == 1
    assert bounded_engine.connection_pool_owner._pool.get_stats()["pool_size"] == 1


def test_native_health_bootstrap_is_interrupted_before_following_statements(bounded_engine):
    owner = bounded_engine.connection_pool_owner
    original = owner._check
    following = []

    def slow_bootstrap(connection):
        connection.execute("SELECT pg_sleep(1)")
        following.append("after slow bootstrap")
        original(connection)

    owner._check = slow_bootstrap
    started = monotonic()
    with comparison_scope(ComparisonDeadline(started + .08)), pytest.raises(ComparisonStopped):
        bounded_engine.connect()
    assert monotonic() - started < .4
    assert not following


def test_native_query_from_existing_event_loop_requires_no_nested_runner(bounded_engine):
    async def caller():
        with comparison_scope(ComparisonDeadline(monotonic() + 2)), bounded_engine.connect() as connection:
            return connection.scalar(text("SELECT 1"))

    assert asyncio.run(caller()) == 1


def test_native_broken_invalidation_and_repeated_close_return_exactly_once(bounded_engine):
    lease = bounded_engine.raw_connection()
    raw = lease.driver_connection
    owner = bounded_engine.connection_pool_owner
    before = owner._pool.get_stats().get("returns_bad", 0)
    raw.pgconn.finish()
    lease.invalidate()
    raw.close()
    raw.close()
    lease.close()
    assert owner._pool.get_stats().get("returns_bad", 0) == before + 1
    with bounded_engine.connect() as connection:
        assert connection.scalar(text("SELECT 1")) == 1
    assert owner._pool.get_stats()["pool_size"] == 1

"""Quota policy with fake persistence/providers; never calls a network or database."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from api.config import Settings, settings
from api.services import public_enrichment, route_budget

QUOTAS = {
    "ROUTE_TASK_CALL_BUDGET": 20,
    "ROUTE_DAY_CALL_BUDGET": 100,
    "ROUTE_MONTH_CALL_BUDGET": 1000,
    "ENRICHMENT_DAY_CALL_BUDGET": 100,
    "ENRICHMENT_MONTH_CALL_BUDGET": 1000,
}


@pytest.mark.parametrize("field,default", QUOTAS.items())
def test_explicit_env_null_and_unchanged_defaults(monkeypatch, field, default):
    monkeypatch.delenv(field, raising=False)
    args = {
        "_env_file": None,
        "APP_ENV": "test",
        "DATABASE_URL": "unused",
        "FRONTEND_ORIGIN": "unused",
    }
    assert getattr(Settings(**args), field) == default
    for value, expected in [("null", None), (" NULL ", None), ("0", 0), ("7", 7)]:
        monkeypatch.setenv(field, value)
        assert getattr(Settings(**args), field) == expected
    for value in ["", "unlimited", "-1"]:
        monkeypatch.setenv(field, value)
        with pytest.raises(ValidationError):
            Settings(**args)


def health():
    local = datetime.now(UTC).astimezone(ZoneInfo("Asia/Singapore"))
    return SimpleNamespace(
        circuit_open_until=None,
        call_budget_state={
            "day": local.date().isoformat(),
            "month": local.strftime("%Y-%m"),
            "day_count": 1_000_000,
            "month_count": 1_000_000,
        },
    )


def route_case(monkeypatch, *, active=0):
    for field in QUOTAS:
        monkeypatch.setattr(settings, field, None)
    monkeypatch.setattr(settings, "ROUTE_PROVIDER_ENABLED", True)
    monkeypatch.setattr(settings, "ROUTE_MAX_CONCURRENT_CALLS", 2)
    state = health()
    session = MagicMock()
    session.__enter__.return_value = session
    session.get.side_effect = [state, None]
    session.scalar.side_effect = [1_000_000, active]
    monkeypatch.setattr(route_budget, "Session", lambda _: session)
    provider = MagicMock(name="fixture-provider")
    provider.name, provider.version = "fixture", "1"
    provider.calculate.return_value = SimpleNamespace(
        status="available", itineraries=[object()]
    )
    wrapper = route_budget.BudgetedRouteProvider(
        provider, bind=None, user_id="fixture", task_id=uuid4()
    )
    return wrapper, provider, state


def test_unlimited_route_still_accounts_every_reservation(monkeypatch):
    wrapper, provider, state = route_case(monkeypatch)
    wrapper.calculate(object())
    provider.calculate.assert_called_once()
    assert state.call_budget_state["day_count"] == 1_000_001
    assert state.call_budget_state["month_count"] == 1_000_001


@pytest.mark.parametrize("field", list(QUOTAS)[:3])
@pytest.mark.parametrize("limit", [0, 1_000_000])
def test_each_finite_route_quota_still_blocks_without_io(monkeypatch, field, limit):
    wrapper, provider, state = route_case(monkeypatch)
    monkeypatch.setattr(settings, field, limit)
    with pytest.raises(route_budget.RouteBudgetError):
        wrapper.calculate(object())
    provider.calculate.assert_not_called()
    assert state.call_budget_state["day_count"] == 1_000_000


def test_unlimited_route_retains_concurrency(monkeypatch):
    wrapper, provider, _ = route_case(monkeypatch, active=2)
    with pytest.raises(route_budget.RouteConcurrencyError):
        wrapper.calculate(object())
    provider.calculate.assert_not_called()


def search_case(monkeypatch, *, active=0):
    monkeypatch.setattr(settings, "ONEMAP_SEARCH_TOKEN", "fixture-not-live")
    monkeypatch.setattr(settings, "ENRICHMENT_DAY_CALL_BUDGET", None)
    monkeypatch.setattr(settings, "ENRICHMENT_MONTH_CALL_BUDGET", None)
    state = health()
    session = MagicMock()
    session.scalar.side_effect = [state, active]
    job = SimpleNamespace(id=uuid4(), payload={})
    return session, state, job


def test_unlimited_search_still_accounts_every_reservation(monkeypatch):
    session, state, job = search_case(monkeypatch)
    public_enrichment.reserve_search(session, job)
    assert state.call_budget_state["day_count"] == 1_000_001
    assert state.call_budget_state["month_count"] == 1_000_001
    assert job.payload["http_reserved"] is True
    assert len(job.payload["attempt_history"]) == 1


@pytest.mark.parametrize("field", list(QUOTAS)[3:])
@pytest.mark.parametrize("limit", [0, 1_000_000])
def test_each_finite_search_quota_still_blocks(monkeypatch, field, limit):
    session, state, job = search_case(monkeypatch)
    monkeypatch.setattr(settings, field, limit)
    with pytest.raises(public_enrichment.PublicBudgetUnavailable):
        public_enrichment.reserve_search(session, job)
    assert state.call_budget_state["day_count"] == 1_000_000
    assert job.payload == {}


def test_unlimited_search_retains_concurrency(monkeypatch):
    session, state, job = search_case(monkeypatch, active=2)
    with pytest.raises(public_enrichment.PublicEnrichmentUnavailable) as caught:
        public_enrichment.reserve_search(session, job)
    assert caught.value.code == "ENRICHMENT.SEARCH_CONCURRENCY"
    assert state.call_budget_state["day_count"] == 1_000_000
    assert job.payload == {}


def test_health_response_preserves_null_limits(monkeypatch):
    session, _, _ = search_case(monkeypatch)
    session.scalars.return_value = []
    session.get.return_value = None
    response = public_enrichment.public_health(session)
    assert response.model_dump(mode="json")["limits"] == {
        "daily": None,
        "monthly": None,
        "concurrency": 2,
    }

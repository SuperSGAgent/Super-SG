from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from api.acquisition import worker
from api.acquisition.domain import AcquisitionError


@pytest.mark.parametrize(
    "options,scheduled", [({}, True), ({"enqueue_scheduled": False}, False)]
)
def test_manual_worker_claims_jobs_without_creating_scheduled_jobs(
    monkeypatch, options, scheduled
):
    repository = Mock()
    repository.claim_job.return_value = None
    monkeypatch.setattr(
        worker, "SessionFactory", SimpleNamespace(begin=lambda: nullcontext(None))
    )
    monkeypatch.setattr(worker, "AcquisitionRepository", lambda _: repository)

    assert worker.run_once(**options) is False
    repository.claim_job.assert_called_once()
    assert repository.enqueue_due_scheduled_jobs.call_count == int(scheduled)


def test_late_failure_uses_conditional_transition_and_keeps_consumer_alive(monkeypatch):
    repository = Mock()
    repository.claim_job.return_value = SimpleNamespace(
        id="job", lease_owner="worker", snapshot=None
    )
    repository.fail_owned_job.return_value = False
    factory = Mock(return_value=nullcontext(None))
    factory.begin = lambda: nullcontext(None)
    monkeypatch.setattr(worker, "SessionFactory", factory)
    monkeypatch.setattr(worker, "AcquisitionRepository", lambda _: repository)
    monkeypatch.setattr(worker, "network_adapter_for", lambda *a, **k: Mock())
    runner = Mock()
    runner.execute.side_effect = AcquisitionError(
        "WORKER.LEASE_EXPIRED", "cancelled during fetch"
    )
    monkeypatch.setattr(worker, "AcquisitionRunner", lambda *a, **k: runner)
    assert worker.run_once(enqueue_scheduled=False) is True
    repository.fail_owned_job.assert_called_once()
    repository.transition.assert_not_called()

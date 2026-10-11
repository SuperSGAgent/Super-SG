from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from api.acquisition import worker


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

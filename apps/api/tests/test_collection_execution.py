"""Version upgrades affect only new jobs, never historical execution state."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from api.acquisition.adapters import installed_snapshot
from api.acquisition.adapters.shichengzufang import ShichengzufangAdapter
from api.acquisition.domain import AcquisitionError, SourceSnapshot
from api.acquisition.repository import AcquisitionRepository
from api.acquisition.routes import control_job
from api.acquisition.schemas import JobControl
from api.security.auth import AuthenticatedPrincipal


def old_snapshot():
    return SourceSnapshot(
        adapter_version="1.1.0",
        parser_version="shichengzufang-html-v5",
        start_url="https://www.shichengzufang.com/",
    )


def test_new_job_resolves_installed_versions_without_changing_original():
    old = old_snapshot()
    new = installed_snapshot(old)
    assert old.parser_version == "shichengzufang-html-v5"
    assert new.parser_version == ShichengzufangAdapter.parser_version
    assert new.start_url == old.start_url
    with pytest.raises(AcquisitionError, match="version"):
        ShichengzufangAdapter().validate_snapshot(old)


@pytest.mark.parametrize(
    "values",
    [
        {"executor_mode": "browser"},
        {"start_url": "https://unapproved.example/"},
    ],
)
def test_current_versions_do_not_bypass_executor_or_url_guards(values):
    with pytest.raises(AcquisitionError):
        installed_snapshot(old_snapshot().model_copy(update=values))


def test_resume_never_rewrites_old_snapshot_or_progress():
    repository = Mock()
    repository.get_job.return_value = {
        "source_snapshot": old_snapshot().model_dump(),
        "checkpoint": {"item_count": 8},
    }
    with pytest.raises(HTTPException) as rejected:
        control_job(
            "old-job",
            JobControl(action="resume"),
            AuthenticatedPrincipal("reviewer", {}),
            repository,
        )
    assert rejected.value.status_code == 409
    assert rejected.value.detail["code"] == "ADAPTER.VERSION_MISMATCH"
    repository.control_job.assert_not_called()


@pytest.mark.parametrize(
    "age,job_age,available",
    [
        (None, None, False),
        (180, None, False),
        (10, None, True),
        (180, 10, True),
        (180, 180, False),
    ],
)
def test_worker_availability_requires_fresh_consumer_or_owned_job_lease(
    age, job_age, available
):
    now = datetime.now(UTC)
    row = None if age is None else {"last_seen_at": now - timedelta(seconds=age)}
    session = Mock()
    session.execute.side_effect = [
        SimpleNamespace(mappings=lambda: SimpleNamespace(one_or_none=lambda: row)),
        SimpleNamespace(
            scalar_one_or_none=lambda: (
                None if job_age is None else now - timedelta(seconds=job_age)
            )
        ),
    ]
    assert AcquisitionRepository(session).worker_status()["available"] is available

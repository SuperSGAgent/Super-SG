import time

from api.acquisition.adapters import network_adapter_for
from api.acquisition.domain import AcquisitionError
from api.acquisition.executors import HttpExecutor
from api.acquisition.property_type import HdbPropertyResolver
from api.acquisition.repository import AcquisitionRepository
from api.acquisition.service import AcquisitionRunner, failure_status
from api.acquisition.storage import SupabaseObjectStorage
from api.config import settings
from api.persistence.session import SessionFactory
from api.services.operations import heartbeat_if_due
from api.services.user_auth import purge_expired_guest_tasks
from api.workflows.worker import run_once as run_workflow_once


def run_once(*, enqueue_scheduled: bool = True) -> bool:
    with SessionFactory.begin() as session:
        repository = AcquisitionRepository(session)
        enqueue_due = getattr(repository, "enqueue_due_scheduled_jobs", None)
        if enqueue_scheduled and enqueue_due is not None:
            enqueue_due()
        job = repository.claim_job(
            worker_id=settings.ACQUISITION_WORKER_ID,
            lease_seconds=settings.ACQUISITION_LEASE_SECONDS,
        )
    if job is None:
        return False
    with SessionFactory() as session:
        repository = AcquisitionRepository(session)
        try:
            runner = AcquisitionRunner(
                repository,
                network_adapter_for(
                    job.snapshot, property_type_resolver=HdbPropertyResolver()
                ),
                HttpExecutor(),
                SupabaseObjectStorage(
                    settings.ACQUISITION_STORAGE_URL,
                    settings.ACQUISITION_STORAGE_SERVICE_KEY,
                ),
                bucket=settings.ACQUISITION_STAGING_BUCKET,
                lease_seconds=settings.ACQUISITION_LEASE_SECONDS,
            )
            runner.execute(job)
        except AcquisitionError as exc:
            repository.rollback()
            repository.fail_owned_job(
                job.id,
                job.lease_owner,
                failure_status(exc),
                code=exc.code,
                detail=str(exc),
            )
            repository.commit()
        # The worker boundary must persist an honest terminal state for
        # otherwise-unclassified failures before allowing another job claim.
        except Exception as exc:  # noqa: BLE001
            repository.rollback()
            repository.fail_owned_job(
                job.id,
                job.lease_owner,
                "failed",
                code="WORKER.UNEXPECTED",
                detail=str(exc),
            )
            repository.commit()
        return True


def purge_guest_tasks_once() -> int:
    """Delete a bounded batch of expired anonymous task graphs."""
    with SessionFactory.begin() as session:
        return purge_expired_guest_tasks(session)


def run() -> None:
    """Continuously consume queued jobs; process supervision may restart this loop."""
    poll_seconds = max(settings.ACQUISITION_POLL_SECONDS, 0.1)
    while True:
        heartbeat_if_due(
            service_name="acquisition_worker",
            instance_id=settings.ACQUISITION_WORKER_ID,
            details={"queues": ["acquisition", "preferences", "amenities"]},
        )
        workflow_worked = run_workflow_once(
            tool_names={"preferences.snapshot", "listings.enrich_amenities"}
        )
        purge_guest_tasks_once()
        acquisition_worked = run_once()
        if not workflow_worked and not acquisition_worked:
            time.sleep(poll_seconds)

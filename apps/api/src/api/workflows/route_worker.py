from __future__ import annotations

import time

from api.config import settings
from api.persistence.session import SessionFactory
from api.services.advisor_routes import run_route_outbox_once
from api.services.commutes import CommuteService
from api.services.operations import heartbeat_if_due
from api.workflows.worker import run_once


def run() -> None:
    """Consume only private commute route jobs on an isolated queue."""
    poll_seconds = max(settings.ACQUISITION_POLL_SECONDS, 0.1)
    last_purge = float("-inf")
    while True:
        if time.monotonic() - last_purge > 3600:
            with SessionFactory.begin() as session:
                CommuteService(session).purge_private_data()
            last_purge = time.monotonic()
        heartbeat_if_due(
            service_name="route_worker",
            instance_id=settings.ROUTE_WORKER_ID,
            details={
                "queues": ["advisor_private_routes"],
                "provider_configured": bool(settings.ONEMAP_ROUTE_TOKEN.strip()),
                "provider_enabled": settings.ROUTE_PROVIDER_ENABLED,
            },
            status="healthy" if settings.route_provider_ready else "degraded",
        )
        if run_route_outbox_once(worker_id=settings.ROUTE_WORKER_ID):
            continue
        if not run_once(
            tool_names={"routes.calculate_commutes"},
            worker_id=settings.ROUTE_WORKER_ID,
        ):
            time.sleep(poll_seconds)

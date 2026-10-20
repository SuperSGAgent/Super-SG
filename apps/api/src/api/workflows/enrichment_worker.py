"""Public evidence only. Never collects listings or consumes tenant route jobs."""

import time
from uuid import uuid4

from api.config import settings
from api.services.operations import heartbeat_if_due
from api.services.public_enrichment import run_public_once


def run():
    worker_id = settings.ENRICHMENT_WORKER_ID + ":" + uuid4().hex
    while True:
        heartbeat_if_due(
            service_name="public_enrichment_worker",
            instance_id=worker_id,
            status="healthy" if settings.PUBLIC_ENRICHMENT_ENABLED else "degraded",
            details={
                "queues": ["approved_geo", "approved_poi"],
                "enabled": settings.PUBLIC_ENRICHMENT_ENABLED,
            },
        )
        if not run_public_once(worker_id=worker_id):
            time.sleep(max(0.1, settings.ACQUISITION_POLL_SECONDS))

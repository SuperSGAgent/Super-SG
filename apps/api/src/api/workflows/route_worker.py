from __future__ import annotations

import time

from api.config import settings
from api.workflows.worker import run_once


def run() -> None:
    """Consume only private commute route jobs on an isolated queue."""
    poll_seconds = max(settings.ACQUISITION_POLL_SECONDS, 0.1)
    while True:
        if not run_once(
            tool_names={"routes.calculate_commutes"},
            worker_id=settings.ROUTE_WORKER_ID,
        ):
            time.sleep(poll_seconds)

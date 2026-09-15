from __future__ import annotations

import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.dialects.postgresql import insert

from api.persistence.models import ServiceHeartbeat
from api.persistence.session import SessionFactory

HEARTBEAT_INTERVAL_SECONDS = 15.0
_last_heartbeat: dict[tuple[str, str], float] = {}


def source_sha() -> str:
    configured = os.getenv("SUPER_SG_RELEASE_SHA", "").strip().lower()
    if len(configured) == 40 and all(
        character in "0123456789abcdef" for character in configured
    ):
        return configured
    try:
        return subprocess.check_output(
            [
                "git",
                "-C",
                str(Path(__file__).resolve().parents[5]),
                "rev-parse",
                "HEAD",
            ],
            text=True,
            timeout=2,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return "0" * 40


def heartbeat_if_due(
    *,
    service_name: str,
    instance_id: str,
    details: dict[str, Any],
    status: str = "healthy",
    interval_seconds: float = HEARTBEAT_INTERVAL_SECONDS,
) -> bool:
    key = (service_name, instance_id)
    now_monotonic = time.monotonic()
    if now_monotonic - _last_heartbeat.get(key, float("-inf")) < interval_seconds:
        return False

    observed_at = datetime.now(UTC)
    statement = insert(ServiceHeartbeat).values(
        service_name=service_name,
        instance_id=instance_id,
        source_sha=source_sha(),
        status=status,
        details=details,
        last_seen_at=observed_at,
    )
    statement = statement.on_conflict_do_update(
        index_elements=["service_name", "instance_id"],
        set_={
            "source_sha": statement.excluded.source_sha,
            "status": statement.excluded.status,
            "details": statement.excluded.details,
            "last_seen_at": statement.excluded.last_seen_at,
        },
    )
    with SessionFactory.begin() as session:
        session.execute(statement)
    _last_heartbeat[key] = now_monotonic
    return True

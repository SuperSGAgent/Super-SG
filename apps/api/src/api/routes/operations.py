from __future__ import annotations

import os
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from api.config import settings
from api.persistence.session import SessionFactory
from api.security.auth import AuthenticatedPrincipal, authorize_admin_audit
from api.services.migration_contract import expected_database_revision
from api.services.operations import source_sha

EXPECTED_DATABASE_REVISION = expected_database_revision()
WORKER_FRESHNESS_SECONDS = 45

public_router = APIRouter(tags=["operations"])
admin_router = APIRouter(prefix="/api/v1/admin/operations", tags=["admin-operations"])
AuditAdmin = Annotated[AuthenticatedPrincipal, Depends(authorize_admin_audit)]


def operations_session():
    with SessionFactory() as session:
        yield session


Db = Annotated[Session, Depends(operations_session)]


def _database_revisions(session: Session) -> list[str]:
    return [
        str(item)
        for item in session.scalars(
            text("SELECT version_num FROM alembic_version ORDER BY version_num")
        ).all()
    ]


@public_router.get("/ready")
def readiness() -> JSONResponse:
    try:
        with SessionFactory() as session:
            session.execute(text("SELECT 1"))
            revisions = _database_revisions(session)
        ready = revisions == [EXPECTED_DATABASE_REVISION]
        return JSONResponse(
            status_code=200 if ready else 503,
            content={
                "status": "ready" if ready else "not_ready",
                "checks": {
                    "database": "ok",
                    "migration": "ok" if ready else "mismatch",
                },
            },
        )
    except SQLAlchemyError:
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "checks": {"database": "unavailable", "migration": "unknown"},
            },
        )


@admin_router.get("/status")
def operations_status(_principal: AuditAdmin, session: Db) -> dict[str, Any]:
    revisions = _database_revisions(session)
    queue = dict(
        session.execute(
            text("""
                SELECT
                  (SELECT count(*) FROM acquisition_jobs
                    WHERE status IN ('queued','running','retryable'))::int AS acquisition_active,
                  (SELECT count(*) FROM acquisition_jobs
                    WHERE status='running' AND lease_expires_at < now())::int AS acquisition_stale,
                  (SELECT count(*) FROM rental_workflow_tool_runs
                    WHERE status IN ('queued','running','retryable'))::int AS workflow_active,
                  (SELECT count(*) FROM rental_workflow_tool_runs
                    WHERE status='running' AND lease_expires_at < now())::int AS workflow_stale,
                  (SELECT count(*) FROM agent_rollouts WHERE status='running')::int AS rollout_active
            """)
        )
        .mappings()
        .one()
    )
    workers = [
        dict(item)
        for item in session.execute(
            text("""
                SELECT service_name, instance_id, source_sha, status,
                       last_seen_at,
                       last_seen_at >= now() - make_interval(secs => :freshness)
                         AS fresh,
                       details
                FROM service_heartbeats
                ORDER BY service_name, instance_id
            """),
            {"freshness": WORKER_FRESHNESS_SECONDS},
        ).mappings()
    ]
    required_workers = {"acquisition_worker", "route_worker"}
    fresh_worker_names = {
        item["service_name"]
        for item in workers
        if item["fresh"] and item["status"] == "healthy"
    }
    storage_configured = bool(
        settings.ACQUISITION_STORAGE_URL and settings.ACQUISITION_STORAGE_SERVICE_KEY
    )
    route_configured = bool(settings.ONEMAP_ROUTE_TOKEN)
    llm_key_name = settings.LLM_API_KEY_ENV.strip()
    llm_configured = bool(llm_key_name and os.getenv(llm_key_name, "").strip())
    launch_blockers = ["backup_verification_required"]
    if not storage_configured:
        launch_blockers.append("acquisition_storage_not_configured")
    if not llm_configured:
        launch_blockers.append("llm_provider_not_configured")
    if not route_configured:
        launch_blockers.append("route_provider_not_configured")
    if not settings.AUTH_CAPTCHA_CONFIGURED:
        launch_blockers.append("auth_captcha_not_configured")
    if not settings.AUTH_EMAIL_DELIVERY_CONFIGURED:
        launch_blockers.append("auth_email_delivery_not_configured")
    healthy = (
        revisions == [EXPECTED_DATABASE_REVISION]
        and queue["acquisition_stale"] == 0
        and queue["workflow_stale"] == 0
        and required_workers <= fresh_worker_names
    )
    return {
        "status": "ready" if healthy else "attention_required",
        "launch_status": "blocked" if launch_blockers else "ready",
        "launch_blockers": launch_blockers,
        "source_sha": source_sha(),
        "database_revisions": revisions,
        "expected_database_revision": EXPECTED_DATABASE_REVISION,
        "queues": queue,
        "workers": workers,
        "capabilities": {
            "acquisition_storage_configured": storage_configured,
            "llm_provider_configured": llm_configured,
            "route_provider_configured": route_configured,
            "auth_captcha_configured": settings.AUTH_CAPTCHA_CONFIGURED,
            "auth_email_delivery_configured": settings.AUTH_EMAIL_DELIVERY_CONFIGURED,
        },
        "backup": {
            "status": "operator_verification_required",
            "detail": "Verify a recent encrypted backup and isolated restore drill before production launch.",
        },
    }

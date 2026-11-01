from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from api.acquisition.adapters import adapter_for_key, installed_snapshot
from api.acquisition.domain import (
    ClaimedJob,
    ContactData,
    JobMode,
    JobParameters,
    SourceSnapshot,
    StoredObject,
)
from api.acquisition.matching import (
    is_staged_duplicate,
    listing_similarity,
    match_resolution,
)
from api.persistence.models import Listing


class ReviewConflictError(RuntimeError):
    pass


class AcquisitionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_source(
        self,
        *,
        name: str,
        adapter_key: str,
        allowed_domain: str,
        configuration: dict[str, Any],
        enabled: bool,
    ) -> dict[str, Any]:
        row = (
            self.session.execute(
                text("""
            INSERT INTO acquisition_sources(name, adapter_key, allowed_domain, configuration, enabled)
            VALUES (:name, :adapter_key, :domain, CAST(:configuration AS jsonb), :enabled)
            RETURNING id::text, name, adapter_key, allowed_domain, configuration, enabled, created_at
        """),
                {
                    "name": name,
                    "adapter_key": adapter_key,
                    "domain": allowed_domain,
                    "configuration": __import__("json").dumps(configuration),
                    "enabled": enabled,
                },
            )
            .mappings()
            .one()
        )
        return dict(row)

    def list_sources(self) -> list[dict[str, Any]]:
        sources = [
            dict(row)
            for row in self.session.execute(
                text(
                    "SELECT id::text, name, adapter_key, allowed_domain, configuration, enabled, discovery_watermark, last_complete_reconciliation_at, schedule_enabled, incremental_interval_minutes, reconciliation_interval_hours, next_incremental_at, next_reconciliation_at, created_at FROM acquisition_sources WHERE enabled ORDER BY created_at, id"
                )
            ).mappings()
        ]
        for source in sources:
            adapter = adapter_for_key(source["adapter_key"])
            source["configuration"] = {
                **(source["configuration"] or {}),
                "adapterVersion": adapter.adapter_version,
                "parserVersion": adapter.parser_version,
            }
        return sources

    def list_listing_sources(self) -> list[dict[str, Any]]:
        """Return canonical listing sources for source-neutral admin tabs."""
        return [
            dict(row)
            for row in self.session.execute(
                text("""
                    SELECT source.id::text,
                           CASE WHEN lower(COALESCE(source.platform,'')) LIKE '%shichengzufang%'
                                  OR lower(source.name) LIKE '%shichengzufang%'
                                THEN 'Shichengzufang' ELSE source.name END AS name,
                           source.platform,
                           source.source_type,
                           COUNT(listing.id)::int AS listing_count
                    FROM listing_sources source
                    LEFT JOIN listings listing ON listing.source_id=source.id
                    GROUP BY source.id,source.name,source.platform,source.source_type
                    ORDER BY lower(source.name),source.id
                """)
            ).mappings()
        ]

    def update_source_schedule(
        self,
        source_id: str,
        *,
        enabled: bool,
        incremental_interval_minutes: int,
        reconciliation_interval_hours: int,
    ) -> dict[str, Any] | None:
        row = (
            self.session.execute(
                text("""
                    UPDATE acquisition_sources SET schedule_enabled=:enabled,
                      incremental_interval_minutes=:incremental,
                      reconciliation_interval_hours=:reconciliation,
                      next_incremental_at=CASE WHEN :enabled THEN COALESCE(next_incremental_at,now()) ELSE NULL END,
                      next_reconciliation_at=CASE WHEN :enabled THEN COALESCE(next_reconciliation_at,now()) ELSE NULL END,
                      updated_at=now()
                    WHERE id=CAST(:source AS uuid) AND enabled
                    RETURNING id::text,schedule_enabled,incremental_interval_minutes,
                      reconciliation_interval_hours,next_incremental_at,next_reconciliation_at
                """),
                {
                    "source": source_id,
                    "enabled": enabled,
                    "incremental": incremental_interval_minutes,
                    "reconciliation": reconciliation_interval_hours,
                },
            )
            .mappings()
            .one_or_none()
        )
        return None if row is None else dict(row)

    def source_adapter_key(self, source_id: str) -> str | None:
        return self.session.execute(
            text(
                "SELECT adapter_key FROM acquisition_sources "
                "WHERE id=CAST(:source AS uuid)"
            ),
            {"source": source_id},
        ).scalar_one_or_none()

    def enqueue_due_scheduled_jobs(self) -> int:
        now = datetime.now(UTC)
        rows = list(
            self.session.execute(
                text("""
                    SELECT id::text,adapter_key,allowed_domain,configuration,
                      discovery_watermark,incremental_interval_minutes,
                      reconciliation_interval_hours,next_incremental_at,next_reconciliation_at
                    FROM acquisition_sources
                    WHERE enabled AND schedule_enabled
                      AND (next_incremental_at IS NULL OR next_incremental_at<=:now
                        OR next_reconciliation_at IS NULL OR next_reconciliation_at<=:now)
                    ORDER BY id FOR UPDATE SKIP LOCKED
                """),
                {"now": now},
            ).mappings()
        )
        created = 0
        for row in rows:
            # Restored configuration must not bypass the public/manual boundary.
            from api.config import settings

            if row["adapter_key"] == "hozuko" or (
                row["adapter_key"] == "rentinsingapore"
                and settings.APP_ENV.strip().lower()
                not in {"local", "development", "test"}
            ):
                continue
            configuration = row["configuration"] or {}
            snapshot = SourceSnapshot(
                adapter_key=row["adapter_key"],
                adapter_version=configuration.get("adapterVersion", "1.1.0"),
                parser_version=configuration.get(
                    "parserVersion", "shichengzufang-html-v6"
                ),
                allowed_domain=row["allowed_domain"],
                start_url=configuration.get(
                    "startUrl", f"https://{row['allowed_domain']}/"
                ),
                executor_mode=configuration.get("executorMode", "http"),
            )
            item_limit = configuration.get("itemLimit")
            page_limit = configuration.get("pageLimit")
            item_limit = int(item_limit) if item_limit is not None else None
            page_limit = int(page_limit) if page_limit is not None else None
            request_interval = int(configuration.get("requestIntervalMs", 1000))
            if row["adapter_key"] in {"rentinsingapore", "hozuko"}:
                request_interval = max(request_interval, 2_000)
            next_incremental = row["next_incremental_at"]
            next_reconciliation = row["next_reconciliation_at"]
            if next_incremental is None or next_incremental <= now:
                overlap = 24
                watermark = row["discovery_watermark"]
                published_from = (
                    watermark - timedelta(hours=overlap)
                    if watermark is not None
                    else now - timedelta(hours=24)
                )
                if not self._has_active_job(row["id"], JobMode.INCREMENTAL):
                    self.create_job(
                        source_id=row["id"],
                        requested_by="system:scheduler",
                        snapshot=snapshot,
                        parameters=JobParameters(
                            item_limit=item_limit,
                            page_limit=page_limit,
                            request_interval_ms=request_interval,
                            mode=JobMode.INCREMENTAL,
                            published_from=published_from,
                            published_to=now,
                            overlap_hours=overlap,
                        ),
                    )
                    created += 1
                next_incremental = now + timedelta(
                    minutes=row["incremental_interval_minutes"]
                )
            if next_reconciliation is None or next_reconciliation <= now:
                if not self._has_active_job(
                    row["id"], JobMode.INVENTORY_RECONCILIATION
                ):
                    self.create_job(
                        source_id=row["id"],
                        requested_by="system:scheduler",
                        snapshot=snapshot,
                        parameters=JobParameters(
                            item_limit=item_limit,
                            page_limit=page_limit,
                            request_interval_ms=request_interval,
                            mode=JobMode.INVENTORY_RECONCILIATION,
                        ),
                    )
                    created += 1
                next_reconciliation = now + timedelta(
                    hours=row["reconciliation_interval_hours"]
                )
            self.session.execute(
                text("""
                    UPDATE acquisition_sources SET next_incremental_at=:incremental,
                      next_reconciliation_at=:reconciliation,updated_at=now()
                    WHERE id=CAST(:source AS uuid)
                """),
                {
                    "source": row["id"],
                    "incremental": next_incremental,
                    "reconciliation": next_reconciliation,
                },
            )
        return created

    def _has_active_job(self, source_id: str, mode: JobMode) -> bool:
        return bool(
            self.session.execute(
                text("""
                    SELECT EXISTS(
                      SELECT 1 FROM acquisition_jobs
                      WHERE source_id=CAST(:source AS uuid)
                        AND status IN ('queued','running','retryable','paused')
                        AND COALESCE(parameters->>'mode','incremental')=:mode
                    )
                """),
                {"source": source_id, "mode": mode.value},
            ).scalar_one()
        )

    def create_job(
        self,
        *,
        source_id: str,
        requested_by: str,
        snapshot: SourceSnapshot,
        parameters: JobParameters,
    ) -> dict[str, Any]:
        import json

        requested_snapshot = snapshot
        snapshot = installed_snapshot(snapshot)
        row = (
            self.session.execute(
                text("""
            INSERT INTO acquisition_jobs(source_id, requested_by, source_snapshot, parameters)
            SELECT id, :requested_by, CAST(:snapshot AS jsonb), CAST(:parameters AS jsonb)
            FROM acquisition_sources WHERE id = CAST(:source_id AS uuid) AND enabled
              AND adapter_key = :adapter_key
              AND allowed_domain = :allowed_domain
            RETURNING id::text, source_id::text, requested_by, status, source_snapshot, parameters, checkpoint, created_at
        """),
                {
                    "source_id": source_id,
                    "requested_by": requested_by,
                    "adapter_key": snapshot.adapter_key,
                    "allowed_domain": snapshot.allowed_domain,
                    "snapshot": json.dumps(snapshot.model_dump(mode="json")),
                    "parameters": json.dumps(parameters.model_dump(mode="json")),
                },
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise LookupError("enabled source not found")
        self.add_event(row["id"], "job.created", {"requested_by": requested_by})
        if requested_snapshot != snapshot:
            self.add_event(
                row["id"],
                "job.versions_resolved",
                {
                    "requested_adapter_version": requested_snapshot.adapter_version,
                    "requested_parser_version": requested_snapshot.parser_version,
                    "adapter_version": snapshot.adapter_version,
                    "parser_version": snapshot.parser_version,
                },
            )
        return dict(row)

    def worker_status(self) -> dict[str, Any]:
        row = (
            self.session.execute(
                text("""
            SELECT instance_id,last_seen_at,status FROM service_heartbeats
            WHERE service_name='acquisition_worker'
            ORDER BY last_seen_at DESC LIMIT 1
        """)
            )
            .mappings()
            .one_or_none()
        )
        now = datetime.now(UTC)
        # Long collection runs also renew their durable job lease heartbeat.
        job_heartbeat = self.session.execute(
            text("""
            SELECT max(heartbeat_at) FROM acquisition_jobs
            WHERE status='running' AND lease_expires_at>now()
        """)
        ).scalar_one_or_none()
        observed = max(
            (
                value
                for value in [row["last_seen_at"] if row else None, job_heartbeat]
                if value is not None
            ),
            default=None,
        )
        return {
            "available": observed is not None and (now - observed).total_seconds() < 90,
            "last_seen_at": observed,
        }

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        row = (
            self.session.execute(
                text(
                    "SELECT id::text, source_id::text, requested_by, status, source_snapshot, parameters, checkpoint, lease_owner, lease_expires_at, heartbeat_at, attempt_count, last_error_code, last_error_detail, created_at, updated_at FROM acquisition_jobs WHERE id = CAST(:id AS uuid)"
                ),
                {"id": job_id},
            )
            .mappings()
            .one_or_none()
        )
        return None if row is None else dict(row)

    def list_jobs(self, *, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.session.execute(
            text("""
            SELECT id::text, source_id::text, requested_by, status, source_snapshot,
                   parameters, checkpoint, lease_owner, lease_expires_at, heartbeat_at,
                   attempt_count, last_error_code, last_error_detail, created_at, updated_at
            FROM acquisition_jobs
            ORDER BY created_at DESC, id DESC
            LIMIT :limit
        """),
            {"limit": limit},
        ).mappings()
        return [dict(row) for row in rows]

    def list_items(
        self,
        *,
        status: str | None = None,
        job_id: str | None = None,
        include_duplicates: bool = False,
        include_availability_warnings: bool = False,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        rows = self.session.execute(
            text("""
            SELECT i.id::text, i.source_id::text, i.external_id, i.source_url, i.latest_revision_id::text,
                   i.review_status, i.review_reason, i.consecutive_missing_runs,
                   i.first_seen_at, i.last_seen_at, i.core_listing_id::text,
                   i.match_listing_id::text, i.match_score, i.match_resolution, i.match_signals,
                   COALESCE(i.core_listing_id, exact_core.id,
                     CASE WHEN i.match_resolution='auto_update' THEN i.match_listing_id END
                   )::text AS database_listing_id,
                   CASE
                     WHEN i.review_status='pending_review'
                       AND i.review_reason='material_change'
                       AND COALESCE(i.core_listing_id, exact_core.id,
                         CASE WHEN i.match_resolution='auto_update' THEN i.match_listing_id END
                       ) IS NOT NULL THEN 'update_pending'
                     WHEN COALESCE(i.core_listing_id, exact_core.id,
                       CASE WHEN i.match_resolution='auto_update' THEN i.match_listing_id END
                     ) IS NOT NULL THEN 'already_in_database'
                     WHEN i.review_reason='high_similarity_duplicate' THEN 'duplicate_suppressed'
                     ELSE 'new'
                   END AS database_status,
                   CASE
                     WHEN i.review_status='pending_review'
                       AND i.review_reason='material_change'
                       AND COALESCE(i.core_listing_id, exact_core.id,
                         CASE WHEN i.match_resolution='auto_update' THEN i.match_listing_id END
                       ) IS NOT NULL THEN 'database_update_pending'
                     WHEN COALESCE(i.core_listing_id, exact_core.id,
                       CASE WHEN i.match_resolution='auto_update' THEN i.match_listing_id END
                     ) IS NOT NULL THEN 'approved_database'
                     WHEN i.review_reason='high_similarity_duplicate' THEN 'duplicate_suppressed'
                     WHEN selected_job.id IS NULL THEN 'awaiting_approval'
                     WHEN selected_job.id IS NOT NULL
                       AND i.first_seen_at < selected_job.created_at
                       THEN 'previously_captured'
                     ELSE 'first_seen_in_job'
                   END AS capture_status,
                   (
                     i.review_status='pending_review'
                     AND COALESCE(i.review_reason,'')<>'high_similarity_duplicate'
                     AND (
                       COALESCE(i.core_listing_id, exact_core.id,
                         CASE WHEN i.match_resolution='auto_update' THEN i.match_listing_id END
                       ) IS NULL
                       OR i.review_reason='material_change'
                     )
                   ) AS review_eligible,
                   exact_core.status AS database_listing_status,
                   exact_core.publication_status AS database_publication_status,
                   i.created_at, i.updated_at, r.parsed_payload, r.material_diff, r.observed_at,
                   r.source_published_at, r.source_updated_at,
                   r.raw_bucket, r.raw_path, r.raw_sha256, r.raw_byte_size,
                   r.raw_content_type, r.parser_version, r.ai_payload,
                   COALESCE((SELECT jsonb_agg(jsonb_build_object(
                     'id',m.id::text,'source_url',m.source_url,'position',m.position,
                     'bucket',m.bucket,'object_path',m.object_path,'sha256',m.sha256,
                     'byte_size',m.byte_size,'mime_type',m.mime_type,'status',m.status)
                     ORDER BY m.position,m.id) FROM acquisition_media m
                     WHERE m.revision_id=r.id AND m.status<>'filtered'), '[]'::jsonb) AS media,
                   COALESCE((SELECT jsonb_agg(jsonb_build_object(
                     'listing_id',l.id::text,'kind','source_external_id'))
                     FROM listing_sources ls JOIN listings l ON l.source_id=ls.id
                     WHERE ls.source_type='property_portal'
                       AND lower(ls.platform)=lower(s.allowed_domain)
                       AND l.external_listing_id=i.external_id), '[]'::jsonb) AS duplicate_hints
            FROM acquisition_items i
            JOIN acquisition_sources s ON s.id=i.source_id
            LEFT JOIN acquisition_revisions r ON r.id = i.latest_revision_id
            LEFT JOIN acquisition_jobs selected_job
              ON selected_job.id=CAST(:job_id AS uuid)
            LEFT JOIN LATERAL (
              SELECT listing.id,listing.status,listing.publication_status
              FROM listing_sources listing_source
              JOIN listings listing ON listing.source_id=listing_source.id
              WHERE listing_source.source_type='property_portal'
                AND lower(listing_source.platform)=lower(s.allowed_domain)
                AND listing.external_listing_id=i.external_id
              ORDER BY listing.updated_at DESC,listing.id
              LIMIT 1
            ) exact_core ON true
            WHERE (
                CAST(:status AS text) IS NULL
                OR i.review_status = :status
                OR (CAST(:include_warnings AS boolean)
                    AND i.review_reason='suspected_unavailable')
              )
              AND (CAST(:include_duplicates AS boolean)
                   OR COALESCE(i.review_reason,'')<>'high_similarity_duplicate')
              AND (
                CAST(:job_id AS uuid) IS NULL
                OR EXISTS (
                  SELECT 1 FROM acquisition_job_events event
                  JOIN acquisition_jobs job
                    ON job.id=event.job_id AND job.source_id=i.source_id
                  WHERE event.job_id=CAST(:job_id AS uuid)
                    AND event.event_type IN (
                      'item.accepted','item.unchanged','item.cached_in_window'
                    )
                    AND event.payload->>'external_id'=i.external_id
                )
              )
            ORDER BY r.source_published_at ASC NULLS LAST,
                     r.observed_at ASC,
                     i.id ASC
            LIMIT :limit
        """),
            {
                "status": status,
                "job_id": job_id,
                "include_duplicates": include_duplicates,
                "include_warnings": include_availability_warnings,
                "limit": limit,
            },
        ).mappings()
        return [dict(row) for row in rows]

    def claim_job(self, *, worker_id: str, lease_seconds: int) -> ClaimedJob | None:
        now = datetime.now(UTC)
        row = (
            self.session.execute(
                text("""
            WITH candidate AS (
              SELECT id FROM acquisition_jobs
              WHERE status IN ('queued','retryable','running')
                AND (lease_expires_at IS NULL OR lease_expires_at < :now)
              ORDER BY created_at, id FOR UPDATE SKIP LOCKED LIMIT 1
            )
            UPDATE acquisition_jobs j SET status='running', lease_owner=:worker,
              lease_expires_at=:expires, heartbeat_at=:now, started_at=COALESCE(started_at,:now),
              attempt_count=attempt_count+1, updated_at=:now
            FROM candidate WHERE j.id=candidate.id
            RETURNING j.id::text, j.source_id::text, j.source_snapshot, j.parameters, j.checkpoint,
                      j.lease_owner, j.lease_expires_at
        """),
                {
                    "now": now,
                    "expires": now + timedelta(seconds=lease_seconds),
                    "worker": worker_id,
                },
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            return None
        self.add_event(row["id"], "job.claimed", {"worker_id": worker_id})
        return ClaimedJob(
            id=row["id"],
            source_id=row["source_id"],
            snapshot=SourceSnapshot.model_validate(row["source_snapshot"]),
            parameters=JobParameters.model_validate(row["parameters"]),
            checkpoint=row["checkpoint"],
            lease_owner=row["lease_owner"],
            lease_expires_at=row["lease_expires_at"],
        )

    def heartbeat(
        self,
        job_id: str,
        worker_id: str,
        lease_seconds: int,
        checkpoint: dict[str, Any],
    ) -> bool:
        import json

        now = datetime.now(UTC)
        result = self.session.execute(
            text("""
            UPDATE acquisition_jobs SET heartbeat_at=:now, lease_expires_at=:expires,
              checkpoint=CAST(:checkpoint AS jsonb), updated_at=:now
            WHERE id=CAST(:id AS uuid) AND status='running' AND lease_owner=:worker AND lease_expires_at >= :now
        """),
            {
                "id": job_id,
                "worker": worker_id,
                "now": now,
                "expires": now + timedelta(seconds=lease_seconds),
                "checkpoint": json.dumps(checkpoint),
            },
        )
        return result.rowcount == 1

    def transition(
        self,
        job_id: str,
        worker_id: str,
        status: str,
        *,
        code: str | None = None,
        detail: str | None = None,
    ) -> None:
        if status == "completed":
            self._record_comparable_run_omissions(job_id)
            self._advance_source_state(job_id)
        completed = datetime.now(UTC) if status == "completed" else None
        result = self.session.execute(
            text("""
            UPDATE acquisition_jobs SET status=:status, last_error_code=:code, last_error_detail=:detail,
              completed_at=:completed, lease_owner=NULL, lease_expires_at=NULL, updated_at=now()
            WHERE id=CAST(:id AS uuid) AND lease_owner=:worker
        """),
            {
                "id": job_id,
                "worker": worker_id,
                "status": status,
                "code": code,
                "detail": detail,
                "completed": completed,
            },
        )
        if result.rowcount != 1:
            raise RuntimeError("job lease was lost")
        self.add_event(job_id, f"job.{status}", {"code": code, "detail": detail})

    def fail_owned_job(
        self, job_id: str, worker_id: str, status: str, *, code: str, detail: str
    ) -> bool:
        """A late failure must not overwrite pause/cancel or another worker lease."""
        result = self.session.execute(text("""
            UPDATE acquisition_jobs SET status=:status,last_error_code=:code,
              last_error_detail=:detail,lease_owner=NULL,lease_expires_at=NULL,updated_at=now()
            WHERE id=CAST(:id AS uuid) AND status='running' AND lease_owner=:worker
              AND lease_expires_at>=now()
        """), {"id": job_id, "worker": worker_id, "status": status, "code": code, "detail": detail})
        if result.rowcount != 1:
            return False
        self.add_event(job_id, f"job.{status}", {"code": code, "detail": detail})
        return True

    def _record_comparable_run_omissions(self, job_id: str) -> None:
        """Soft-downlist after two omissions in comparable publication coverage.

        Only complete inventory reconciliations participate.  The comparison is
        restricted to the overlap between the source-publication ranges actually
        observed by both runs, so a source-side history truncation cannot make an
        older listing disappear.  Raw acquisition evidence remains untouched.
        """
        rows = list(
            self.session.execute(
                text("""
            WITH current_job AS (
              SELECT id,source_id,source_snapshot,parameters,checkpoint,created_at
              FROM acquisition_jobs WHERE id=CAST(:job AS uuid)
                AND checkpoint->>'coverage_complete'='true'
                AND (COALESCE(source_snapshot->>'adapter_key','shichengzufang')<>'shichengzufang'
                     OR checkpoint->>'source_coverage_complete'='true')
                AND parameters->>'mode'='inventory_reconciliation'
            ), comparable AS (
              SELECT prior.id FROM acquisition_jobs prior,current_job current
              WHERE prior.source_id=current.source_id AND prior.status='completed'
                AND prior.source_snapshot=current.source_snapshot
                AND prior.parameters=current.parameters
                AND prior.checkpoint->>'coverage_complete'='true'
                AND (COALESCE(prior.source_snapshot->>'adapter_key','shichengzufang')<>'shichengzufang'
                     OR prior.checkpoint->>'source_coverage_complete'='true')
                AND prior.created_at < current.created_at
              ORDER BY prior.created_at DESC,prior.id DESC LIMIT 1
            ), current_range AS (
              SELECT min(revision.source_published_at) AS lower_bound,
                     max(revision.source_published_at) AS upper_bound
              FROM current_job current
              JOIN acquisition_job_events event ON event.job_id=current.id
              JOIN acquisition_items observed
                ON observed.source_id=current.source_id
               AND observed.external_id=event.payload->>'external_id'
              JOIN acquisition_revisions revision ON revision.id=observed.latest_revision_id
              WHERE event.event_type IN ('item.accepted','item.unchanged')
                AND revision.source_published_at IS NOT NULL
            ), prior_range AS (
              SELECT min(revision.source_published_at) AS lower_bound,
                     max(revision.source_published_at) AS upper_bound
              FROM comparable prior
              JOIN acquisition_job_events event ON event.job_id=prior.id
              JOIN acquisition_items observed
                ON observed.external_id=event.payload->>'external_id'
              JOIN current_job current ON observed.source_id=current.source_id
              JOIN acquisition_revisions revision ON revision.id=observed.latest_revision_id
              WHERE event.event_type IN ('item.accepted','item.unchanged')
                AND revision.source_published_at IS NOT NULL
            ), overlap AS (
              SELECT GREATEST(current_range.lower_bound,prior_range.lower_bound) AS lower_bound,
                     LEAST(current_range.upper_bound,prior_range.upper_bound) AS upper_bound
              FROM current_range,prior_range
              WHERE GREATEST(current_range.lower_bound,prior_range.lower_bound)
                    <= LEAST(current_range.upper_bound,prior_range.upper_bound)
            )
            UPDATE acquisition_items item SET
              consecutive_missing_runs=item.consecutive_missing_runs+1,
              review_reason=CASE
                WHEN item.consecutive_missing_runs+1 >= 2
                  THEN 'confirmed_unavailable'
                ELSE 'suspected_unavailable' END,
              updated_at=now()
            FROM current_job,overlap,acquisition_revisions latest_revision
            WHERE EXISTS (SELECT 1 FROM comparable)
              AND item.source_id=current_job.source_id
              AND item.review_status='approved'
              AND item.core_listing_id IS NOT NULL
              AND item.last_seen_job_id IS DISTINCT FROM current_job.id
              AND latest_revision.id=item.latest_revision_id
              AND latest_revision.source_published_at>=overlap.lower_bound
              AND latest_revision.source_published_at<=overlap.upper_bound
            RETURNING item.core_listing_id::text,
                      item.consecutive_missing_runs AS missing_runs
        """),
                {"job": job_id},
            ).mappings()
        )
        listing_ids = sorted(
            {
                row["core_listing_id"]
                for row in rows
                if row["core_listing_id"] is not None and row["missing_runs"] >= 2
            }
        )
        downlisted_count = 0
        if listing_ids:
            downlisted_count = self.session.execute(
                text("""
                    WITH targets AS (
                      SELECT id FROM listings
                      WHERE id=ANY(CAST(:listing_ids AS uuid[]))
                        AND (status IS DISTINCT FROM 'unavailable'
                             OR publication_status IS DISTINCT FROM 'archived')
                    ), latest AS (
                      SELECT DISTINCT ON (observation.listing_id) observation.*
                      FROM listing_observations observation
                      JOIN targets ON targets.id=observation.listing_id
                      ORDER BY observation.listing_id,observation.observed_at DESC,
                               observation.created_at DESC,observation.id DESC
                    ), history AS (
                      INSERT INTO listing_observations(
                        id,listing_id,observed_at,asking_rent,currency,available_from,
                        availability_text,max_occupants,status,bedrooms,bathrooms,
                        area_sqft,floor,unit_number,
                        furnishing,lease_term,listing_url,title,description,
                        normalization_rule_set_version,source_provenance,
                        normalization_metadata
                      )
                      SELECT gen_random_uuid(),listing_id,now(),asking_rent,currency,
                        available_from,availability_text,max_occupants,'unavailable',
                        bedrooms,bathrooms,area_sqft,
                        floor,unit_number,furnishing,lease_term,listing_url,title,
                        description,normalization_rule_set_version,
                        source_provenance,normalization_metadata
                      FROM latest RETURNING listing_id
                    )
                    UPDATE listings listing SET status='unavailable',
                      publication_status='archived',updated_at=now()
                    WHERE listing.id IN (SELECT listing_id FROM history)
                """),
                {"listing_ids": listing_ids},
            ).rowcount
        if rows:
            self.add_event(
                job_id,
                "items.omitted",
                {
                    "count": len(rows),
                    "first_warning_count": sum(
                        row["missing_runs"] == 1 for row in rows
                    ),
                    "downlisted_count": downlisted_count,
                    "comparison": "overlapping_source_publication_range",
                },
            )

    def _advance_source_state(self, job_id: str) -> None:
        """Advance source watermarks only after a fully covered successful run."""
        self.session.execute(
            text("""
            UPDATE acquisition_sources source SET
              discovery_watermark=CASE
                WHEN job.parameters->>'mode'='incremental'
                  AND job.parameters->>'published_to' IS NOT NULL
                THEN GREATEST(
                  source.discovery_watermark,
                  LEAST(CAST(job.parameters->>'published_to' AS timestamptz),now())
                )
                ELSE source.discovery_watermark END,
              last_complete_reconciliation_at=CASE
                WHEN job.parameters->>'mode'='inventory_reconciliation' THEN now()
                ELSE source.last_complete_reconciliation_at END,
              updated_at=now()
            FROM acquisition_jobs job
            WHERE job.id=CAST(:job AS uuid)
              AND source.id=job.source_id
              AND job.checkpoint->>'coverage_complete'='true'
              AND (COALESCE(job.source_snapshot->>'adapter_key','shichengzufang')<>'shichengzufang'
                   OR job.checkpoint->>'source_coverage_complete'='true')
        """),
            {"job": job_id},
        )

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    def control_job(self, job_id: str, action: str) -> bool:
        mapping = {
            "pause": ("paused", ("queued", "running", "retryable")),
            "resume": ("queued", ("paused",)),
            "cancel": ("cancelled", ("queued", "running", "paused", "retryable")),
        }
        target, allowed = mapping[action]
        result = self.session.execute(
            text(
                "UPDATE acquisition_jobs SET status=:target, lease_owner=NULL, lease_expires_at=NULL, updated_at=now() WHERE id=CAST(:id AS uuid) AND status = ANY(:allowed)"
            ),
            {"id": job_id, "target": target, "allowed": list(allowed)},
        )
        if result.rowcount:
            self.add_event(job_id, f"job.{action}d", {})
        return result.rowcount == 1

    def add_event(self, job_id: str, event_type: str, payload: dict[str, Any]) -> None:
        import json

        self.session.execute(
            text(
                "INSERT INTO acquisition_job_events(job_id,event_type,payload) VALUES (CAST(:job AS uuid),:type,CAST(:payload AS jsonb))"
            ),
            {"job": job_id, "type": event_type, "payload": json.dumps(payload)},
        )

    def reconcile_incremental_window(
        self,
        *,
        job_id: str,
        source_id: str,
        published_from: datetime,
        published_to: datetime,
    ) -> dict[str, int]:
        """Union discovery with previously proven in-window evidence.

        Disappearance is handled by inventory reconciliation, so an incremental
        run must not lose a known in-window listing merely because the source
        temporarily omitted it from a later page snapshot.
        """
        self.session.execute(
            text("""
                INSERT INTO acquisition_job_events(job_id,event_type,payload)
                SELECT CAST(:job AS uuid),'item.cached_in_window',
                       jsonb_build_object(
                         'external_id',item.external_id,
                         'source_url',item.source_url,
                         'evidence','previously_observed_in_frozen_window'
                       )
                FROM acquisition_items item
                JOIN acquisition_revisions revision
                  ON revision.id=item.latest_revision_id
                WHERE item.source_id=CAST(:source AS uuid)
                  AND revision.source_published_at>=:published_from
                  AND revision.source_published_at<:published_to
                  AND COALESCE(item.review_reason,'')<>'high_similarity_duplicate'
                  AND NOT EXISTS (
                    SELECT 1 FROM acquisition_job_events event
                    WHERE event.job_id=CAST(:job AS uuid)
                      AND event.event_type IN (
                        'item.accepted','item.unchanged','item.cached_in_window'
                      )
                      AND event.payload->>'external_id'=item.external_id
                  )
            """),
            {
                "job": job_id,
                "source": source_id,
                "published_from": published_from,
                "published_to": published_to,
            },
        )
        row = (
            self.session.execute(
                text("""
                SELECT
                  count(*) FILTER (
                    WHERE COALESCE(item.review_reason,'')<>'high_similarity_duplicate'
                  ) AS retained_count,
                  count(*) FILTER (
                    WHERE item.review_reason='high_similarity_duplicate'
                  ) AS duplicate_count,
                  count(*) FILTER (
                    WHERE COALESCE(item.review_reason,'')<>'high_similarity_duplicate'
                      AND EXISTS (
                        SELECT 1 FROM acquisition_job_events event
                        WHERE event.job_id=CAST(:job AS uuid)
                          AND event.event_type='item.cached_in_window'
                          AND event.payload->>'external_id'=item.external_id
                      )
                  ) AS cached_count
                FROM acquisition_items item
                JOIN acquisition_revisions revision
                  ON revision.id=item.latest_revision_id
                WHERE item.source_id=CAST(:source AS uuid)
                  AND revision.source_published_at>=:published_from
                  AND revision.source_published_at<:published_to
            """),
                {
                    "job": job_id,
                    "source": source_id,
                    "published_from": published_from,
                    "published_to": published_to,
                },
            )
            .mappings()
            .one()
        )
        return {
            "retained_count": int(row["retained_count"] or 0),
            "duplicate_count": int(row["duplicate_count"] or 0),
            "cached_count": int(row["cached_count"] or 0),
        }

    def latest_payload(self, source_id: str, external_id: str) -> dict[str, Any] | None:
        value = self.session.execute(
            text("""
            SELECT r.parsed_payload FROM acquisition_items i
            JOIN acquisition_revisions r ON r.id=i.latest_revision_id
            WHERE i.source_id=CAST(:source AS uuid) AND i.external_id=:external
        """),
            {"source": source_id, "external": external_id},
        ).scalar_one_or_none()
        return value

    def latest_revision_id(self, item_id: str) -> str:
        revision_id = self.session.execute(
            text(
                "SELECT latest_revision_id::text FROM acquisition_items "
                "WHERE id=CAST(:item AS uuid)"
            ),
            {"item": item_id},
        ).scalar_one_or_none()
        if revision_id is None:
            raise RuntimeError("accepted acquisition item has no latest revision")
        return revision_id

    def contact_snapshot_matches(
        self, source_id: str, external_id: str, parser_version: str, contact: ContactData
    ) -> bool:
        row = self.session.execute(
            text("""
            SELECT r.parser_version, c.contact_payload
            FROM acquisition_items i
            JOIN acquisition_revisions r ON r.id=i.latest_revision_id
            LEFT JOIN acquisition_contacts c ON c.revision_id=r.id
            WHERE i.source_id=CAST(:source AS uuid) AND i.external_id=:external
            """),
            {"source": source_id, "external": external_id},
        ).mappings().one_or_none()
        return bool(
            row is not None
            and row["parser_version"] == parser_version
            and ContactData.model_validate(row["contact_payload"] or {}) == contact
        )

    def revision_contacts(
        self, item_id: str, revision_id: str
    ) -> dict[str, Any] | None:
        row = (
            self.session.execute(
                text("""
            SELECT r.item_id::text, r.id::text AS revision_id, r.parser_version,
                   COALESCE(c.contact_payload, '{}'::jsonb) AS contact
            FROM acquisition_revisions r
            LEFT JOIN acquisition_contacts c ON c.revision_id=r.id
            WHERE r.item_id=CAST(:item AS uuid) AND r.id=CAST(:revision AS uuid)
            """),
                {"item": item_id, "revision": revision_id},
            )
            .mappings()
            .one_or_none()
        )
        return dict(row) if row is not None else None

    def known_stored_object(
        self, sha256: str, content_type: str
    ) -> StoredObject | None:
        """Reuse storage proven by committed acquisition evidence."""
        row = (
            self.session.execute(
                text("""
                SELECT bucket,object_path,sha256,byte_size,mime_type
                FROM acquisition_media
                WHERE sha256=:sha AND mime_type=:content_type
                UNION ALL
                SELECT raw_bucket,raw_path,raw_sha256,raw_byte_size,raw_content_type
                FROM acquisition_revisions
                WHERE raw_sha256=:sha AND raw_content_type=:content_type
                LIMIT 1
            """),
                {"sha": sha256, "content_type": content_type},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        return StoredObject(
            bucket=row["bucket"],
            path=row["object_path"],
            sha256=row["sha256"],
            byte_size=row["byte_size"],
            content_type=row["mime_type"],
        )

    def latest_media_objects(
        self, source_id: str, external_id: str
    ) -> dict[str, StoredObject] | None:
        item = (
            self.session.execute(
                text("""
                SELECT id::text,latest_revision_id::text
                FROM acquisition_items
                WHERE source_id=CAST(:source AS uuid) AND external_id=:external
            """),
                {"source": source_id, "external": external_id},
            )
            .mappings()
            .one_or_none()
        )
        if item is None or item["latest_revision_id"] is None:
            return None
        rows = self.session.execute(
            text("""
                SELECT source_url,bucket,object_path,sha256,byte_size,mime_type
                FROM acquisition_media
                WHERE revision_id=CAST(:revision AS uuid)
                  AND status IN ('staged','promoted')
                ORDER BY position,id
            """),
            {"revision": item["latest_revision_id"]},
        ).mappings()
        return {
            row["source_url"]: StoredObject(
                bucket=row["bucket"],
                path=row["object_path"],
                sha256=row["sha256"],
                byte_size=row["byte_size"],
                content_type=row["mime_type"],
            )
            for row in rows
        }

    def touch_unchanged_item(
        self,
        *,
        job_id: str,
        source_id: str,
        external_id: str,
        source_url: str,
        observed_at: datetime,
    ) -> str | None:
        return self.session.execute(
            text("""
                UPDATE acquisition_items SET source_url=:url,
                  last_seen_job_id=CAST(:job AS uuid),
                  last_seen_at=GREATEST(last_seen_at,:observed),
                  consecutive_missing_runs=0,
                  review_status=CASE WHEN review_reason='suspected_unavailable'
                    THEN 'approved' ELSE review_status END,
                  review_reason=CASE WHEN review_reason='suspected_unavailable'
                    THEN NULL ELSE review_reason END,
                  updated_at=now()
                WHERE source_id=CAST(:source AS uuid) AND external_id=:external
                RETURNING id::text
            """),
            {
                "job": job_id,
                "source": source_id,
                "external": external_id,
                "url": source_url,
                "observed": observed_at,
            },
        ).scalar_one_or_none()

    def find_staged_duplicate(
        self,
        *,
        source_id: str,
        item_id: str,
        external_id: str,
        payload: dict[str, Any],
        image_hashes: set[str],
    ) -> dict[str, Any] | None:
        """Find an older high-confidence duplicate already held in staging."""
        candidates = self.session.execute(
            text("""
                SELECT item.id::text AS item_id,item.external_id,
                       revision.parsed_payload,
                       COALESCE((
                         SELECT array_agg(media.sha256)
                         FROM acquisition_media media
                         WHERE media.revision_id=revision.id
                           AND media.status IN ('staged','promoted')
                       ),ARRAY[]::text[]) AS image_hashes
                FROM acquisition_items item
                JOIN acquisition_items current_item
                  ON current_item.id=CAST(:item AS uuid)
                JOIN acquisition_revisions revision
                  ON revision.id=item.latest_revision_id
                WHERE item.source_id=CAST(:source AS uuid)
                  AND item.id<>CAST(:item AS uuid)
                  AND item.external_id<>:external
                  AND (item.first_seen_at,item.id)
                      < (current_item.first_seen_at,current_item.id)
                  AND item.review_status IN ('pending_review','approved','import_failed')
                  AND COALESCE(item.review_reason,'')<>'high_similarity_duplicate'
                ORDER BY item.first_seen_at,item.id
                LIMIT 1000
            """),
            {"source": source_id, "item": item_id, "external": external_id},
        ).mappings()
        best: dict[str, Any] | None = None
        for candidate in candidates:
            score, signals = listing_similarity(
                payload,
                dict(candidate["parsed_payload"] or {}),
                incoming_image_hashes=image_hashes,
                candidate_image_hashes=set(candidate["image_hashes"] or []),
            )
            if not is_staged_duplicate(score, signals):
                continue
            if best is None or score > best["score"]:
                best = {
                    "item_id": candidate["item_id"],
                    "external_id": candidate["external_id"],
                    "score": score,
                    "signals": signals,
                }
        return best

    def suppress_staged_duplicate(
        self,
        *,
        job_id: str,
        item_id: str,
        revision_id: str,
        external_id: str,
        duplicate: dict[str, Any],
    ) -> bool:
        """Auto-reject only a strongly identified duplicate and retain audit evidence."""
        import json

        signals = {
            **dict(duplicate["signals"]),
            "staged_duplicate_item_id": duplicate["item_id"],
            "staged_duplicate_external_id": duplicate["external_id"],
        }
        changed = self.session.execute(
            text("""
                UPDATE acquisition_items SET review_status='rejected',
                  review_reason='high_similarity_duplicate',match_score=:score,
                  match_resolution='auto_update',match_signals=CAST(:signals AS jsonb),
                  updated_at=now()
                WHERE id=CAST(:item AS uuid)
                  AND latest_revision_id=CAST(:revision AS uuid)
                  AND review_status='pending_review'
                RETURNING id
            """),
            {
                "item": item_id,
                "revision": revision_id,
                "score": duplicate["score"],
                "signals": json.dumps(signals),
            },
        ).scalar_one_or_none()
        if changed is None:
            return False
        self.session.execute(
            text("""
                INSERT INTO acquisition_review_decisions(
                  item_id,revision_id,decision,reviewer_subject,reason,promotion_result
                ) VALUES (
                  CAST(:item AS uuid),CAST(:revision AS uuid),'rejected','system:dedupe',
                  'High-confidence duplicate suppressed before human review',
                  CAST(:result AS jsonb)
                )
            """),
            {
                "item": item_id,
                "revision": revision_id,
                "result": json.dumps(
                    {
                        "duplicate_of_item_id": duplicate["item_id"],
                        "duplicate_of_external_id": duplicate["external_id"],
                        "score": duplicate["score"],
                        "signals": duplicate["signals"],
                    }
                ),
            },
        )
        self.add_event(
            job_id,
            "item.duplicate_suppressed",
            {
                "external_id": external_id,
                "duplicate_item_id": item_id,
                "representative_item_id": duplicate["item_id"],
                "score": duplicate["score"],
            },
        )
        return True

    def accept_revision(
        self,
        *,
        job_id: str,
        source_id: str,
        external_id: str,
        source_url: str,
        observed_at: datetime,
        raw: Any,
        parser_version: str,
        parsed_payload: dict[str, Any],
        diff: dict[str, Any],
        media: list[tuple[str, int, Any]],
        contact_payload: dict[str, Any] | None,
    ) -> tuple[str, bool]:
        import json

        item_id = self.session.execute(
            text("""
            INSERT INTO acquisition_items(
              source_id,external_id,source_url,last_seen_job_id,first_seen_at,last_seen_at
            )
            VALUES (
              CAST(:source AS uuid),:external,:url,CAST(:job AS uuid),:observed,:observed
            )
            ON CONFLICT (source_id,external_id) DO UPDATE SET source_url=EXCLUDED.source_url,
              last_seen_job_id=EXCLUDED.last_seen_job_id,
              last_seen_at=GREATEST(acquisition_items.last_seen_at,EXCLUDED.last_seen_at),
              consecutive_missing_runs=0,
              review_status=CASE WHEN acquisition_items.review_reason='suspected_unavailable'
                THEN 'approved' ELSE acquisition_items.review_status END,
              review_reason=CASE WHEN acquisition_items.review_reason='suspected_unavailable'
                THEN NULL ELSE acquisition_items.review_reason END,
              updated_at=now()
            RETURNING id::text
        """),
            {
                "source": source_id,
                "external": external_id,
                "url": source_url,
                "job": job_id,
                "observed": observed_at,
            },
        ).scalar_one()
        revision = self.session.execute(
            text("""
            INSERT INTO acquisition_revisions(item_id,job_id,source_url,observed_at,raw_bucket,raw_path,
              raw_sha256,raw_byte_size,raw_content_type,parser_version,parsed_payload,material_diff,
              source_published_at,source_updated_at)
            VALUES (CAST(:item AS uuid),CAST(:job AS uuid),:url,:observed,:bucket,:path,:sha,:size,:ctype,
              :parser,CAST(:parsed AS jsonb),CAST(:diff AS jsonb),:published,:source_updated)
            ON CONFLICT (item_id,raw_sha256,parser_version) DO NOTHING RETURNING id::text
        """),
            {
                "item": item_id,
                "job": job_id,
                "url": source_url,
                "observed": observed_at,
                "bucket": raw.bucket,
                "path": raw.path,
                "sha": raw.sha256,
                "size": raw.byte_size,
                "ctype": raw.content_type,
                "parser": parser_version,
                "parsed": json.dumps(parsed_payload, default=str),
                "diff": json.dumps(diff, default=str),
                "published": parsed_payload.get("source_published_at"),
                "source_updated": parsed_payload.get("source_updated_at"),
            },
        ).scalar_one_or_none()
        if revision is None:
            return item_id, False
        for media_url, position, stored in media:
            self.session.execute(
                text("""
                INSERT INTO acquisition_media(revision_id,source_url,position,bucket,object_path,sha256,byte_size,mime_type)
                VALUES (CAST(:revision AS uuid),:url,:position,:bucket,:path,:sha,:size,:mime)
            """),
                {
                    "revision": revision,
                    "url": media_url,
                    "position": position,
                    "bucket": stored.bucket,
                    "path": stored.path,
                    "sha": stored.sha256,
                    "size": stored.byte_size,
                    "mime": stored.content_type,
                },
            )
        if contact_payload and any(contact_payload.values()):
            self.session.execute(
                text(
                    "INSERT INTO acquisition_contacts(revision_id,contact_payload) VALUES(CAST(:revision AS uuid),CAST(:payload AS jsonb))"
                ),
                {"revision": revision, "payload": json.dumps(contact_payload)},
            )
        # Technical-only revisions remain audit history without review noise.
        self.session.execute(
            text("""
            UPDATE acquisition_items SET latest_revision_id=CAST(:revision AS uuid),
              review_status=CASE WHEN CAST(:material AS boolean) THEN 'pending_review' ELSE review_status END,
              review_reason=CASE WHEN CAST(:material AS boolean) THEN 'material_change' ELSE NULL END,
              updated_at=now() WHERE id=CAST(:item AS uuid)
        """),
            {"revision": revision, "item": item_id, "material": bool(diff)},
        )
        self._record_similarity_match(
            item_id=item_id,
            revision_id=revision,
            source_id=source_id,
            external_id=external_id,
            payload=parsed_payload,
            image_hashes={stored.sha256 for _, _, stored in media},
            material_change=bool(diff),
        )
        return item_id, True

    def _record_similarity_match(
        self,
        *,
        item_id: str,
        revision_id: str,
        source_id: str,
        external_id: str,
        payload: dict[str, Any],
        image_hashes: set[str],
        material_change: bool,
    ) -> None:
        import json

        candidates = self.session.execute(
            text("""
            SELECT listing.id::text AS listing_id,
                   listing.external_listing_id,
                   property.address,
                   observation.title,observation.description,observation.asking_rent,
                   observation.bedrooms,
                   COALESCE((SELECT array_agg(media.sha256)
                     FROM listing_media media WHERE media.listing_id=listing.id),ARRAY[]::text[]) AS image_hashes
            FROM acquisition_sources source
            JOIN listing_sources listing_source
              ON listing_source.source_type='property_portal'
             AND lower(listing_source.platform)=lower(source.allowed_domain)
            JOIN listings listing ON listing.source_id=listing_source.id
            LEFT JOIN units unit ON unit.id=listing.unit_id
            LEFT JOIN properties property ON property.id=unit.property_id
            LEFT JOIN LATERAL (
              SELECT title,description,asking_rent,bedrooms
              FROM listing_observations
              WHERE listing_id=listing.id
              ORDER BY observed_at DESC,created_at DESC,id DESC LIMIT 1
            ) observation ON true
            WHERE source.id=CAST(:source AS uuid)
              AND (listing.status IS NULL OR listing.status='active')
            ORDER BY listing.updated_at DESC,listing.id
            LIMIT 500
        """),
            {"source": source_id},
        ).mappings()
        best: tuple[float, dict[str, float | bool], str] | None = None
        for candidate in candidates:
            if candidate["external_listing_id"] == external_id:
                score, signals = 1.0, {"source_external_id": True}
            else:
                score, signals = listing_similarity(
                    payload,
                    dict(candidate),
                    incoming_image_hashes=image_hashes,
                    candidate_image_hashes=set(candidate["image_hashes"] or []),
                )
            if best is None or score > best[0]:
                best = (score, signals, candidate["listing_id"])
        score = best[0] if best is not None else 0.0
        resolution = match_resolution(score)
        self.session.execute(
            text("""
            UPDATE acquisition_items SET
              match_listing_id=CAST(:listing AS uuid),match_score=:score,
              match_resolution=:resolution,match_signals=CAST(:signals AS jsonb),
              core_listing_id=CASE
                WHEN :resolution='auto_update' THEN CAST(:listing AS uuid)
                ELSE core_listing_id END,
              review_status=CASE
                WHEN :resolution='auto_update' AND CAST(:material AS boolean)
                  THEN 'pending_review'
                WHEN :resolution='auto_update' THEN 'approved'
                ELSE review_status END,
              review_reason=CASE
                WHEN :resolution='auto_update' AND CAST(:material AS boolean)
                  THEN 'material_change'
                WHEN :resolution='auto_update' THEN 'already_in_database'
                WHEN :resolution='review' THEN 'possible_duplicate'
                ELSE review_reason END,
              updated_at=now()
            WHERE id=CAST(:item AS uuid) AND latest_revision_id=CAST(:revision AS uuid)
        """),
            {
                "item": item_id,
                "revision": revision_id,
                "listing": best[2] if best is not None else None,
                "score": score,
                "resolution": resolution,
                "signals": json.dumps(best[1] if best is not None else {}),
                "material": material_change,
            },
        )

    def reject_item(
        self, item_id: str, revision_id: str | None, reviewer: str, reason: str
    ) -> bool:
        result = self.session.execute(
            text("""
            WITH changed AS (
              UPDATE acquisition_items SET review_status='rejected', updated_at=now()
              WHERE id=CAST(:item AS uuid)
                AND (CAST(:revision AS uuid) IS NULL OR latest_revision_id=CAST(:revision AS uuid))
                AND review_status='pending_review' RETURNING id,latest_revision_id
            )
            INSERT INTO acquisition_review_decisions(item_id,revision_id,decision,reviewer_subject,reason)
            SELECT id,latest_revision_id,'rejected',:reviewer,:reason FROM changed RETURNING id
        """),
            {
                "item": item_id,
                "revision": revision_id,
                "reviewer": reviewer,
                "reason": reason,
            },
        ).scalar_one_or_none()
        return result is not None

    def review_candidate(
        self, item_id: str, revision_id: str | None = None
    ) -> dict[str, Any]:
        """Lock and return exactly the latest pending revision without contact data."""
        row = (
            self.session.execute(
                text("""
            SELECT i.id::text AS item_id, i.external_id, i.latest_revision_id::text AS revision_id,
                   i.source_url, i.review_reason, i.match_resolution, i.match_score,
                   i.match_signals, s.allowed_domain, r.observed_at, r.parsed_payload,
                   r.raw_bucket,r.raw_path,r.raw_sha256,r.raw_byte_size,r.raw_content_type,
                   ls.id::text AS listing_source_id,
                   COALESCE(
                     i.core_listing_id,
                     l.id,
                     CASE WHEN i.match_resolution='auto_update' THEN i.match_listing_id END
                   )::text AS core_listing_id,
                   COALESCE(
                     l.external_listing_id,
                     (SELECT linked.external_listing_id FROM listings linked
                       WHERE linked.id=COALESCE(
                         i.core_listing_id,
                         CASE WHEN i.match_resolution='auto_update' THEN i.match_listing_id END
                       ))
                   ) AS core_external_id
            FROM acquisition_items i
            JOIN acquisition_sources s ON s.id=i.source_id
            JOIN acquisition_revisions r ON r.id=i.latest_revision_id
            LEFT JOIN listing_sources ls
              ON ls.source_type='property_portal'
             AND lower(ls.platform)=lower(s.allowed_domain)
            LEFT JOIN listings l
              ON l.source_id=ls.id AND l.external_listing_id=i.external_id
            WHERE i.id=CAST(:item AS uuid) AND i.review_status='pending_review'
              AND (CAST(:revision AS uuid) IS NULL OR i.latest_revision_id=CAST(:revision AS uuid))
              AND COALESCE(i.review_reason,'')<>'high_similarity_duplicate'
              AND (
                COALESCE(
                  i.core_listing_id,
                  l.id,
                  CASE WHEN i.match_resolution='auto_update' THEN i.match_listing_id END
                ) IS NULL
                OR i.review_reason='material_change'
              )
            FOR UPDATE OF i
        """),
                {"item": item_id, "revision": revision_id},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise ReviewConflictError("item is not pending at the requested revision")
        result = dict(row)
        if result["listing_source_id"] is None:
            result["listing_source_id"] = self.ensure_portal_listing_source(
                result["allowed_domain"]
            )
        result["media"] = [
            dict(media)
            for media in self.session.execute(
                text("""
            SELECT id::text, source_url, position, bucket, object_path, sha256,
                   byte_size, mime_type, status
            FROM acquisition_media WHERE revision_id=CAST(:revision AS uuid)
              AND status<>'filtered'
            ORDER BY position, id
        """),
                {"revision": result["revision_id"]},
            ).mappings()
        ]
        return result

    def ensure_portal_listing_source(self, platform: str) -> str:
        """Create portal provenance lazily inside the approval transaction."""
        normalized = platform.lower()
        self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"listing-source:{normalized}"},
        )
        source_id = self.session.execute(
            text("""
                SELECT id::text FROM listing_sources
                WHERE source_type='property_portal' AND lower(platform)=:platform
                ORDER BY created_at,id LIMIT 1
            """),
            {"platform": normalized},
        ).scalar_one_or_none()
        if source_id is not None:
            return source_id
        return self.session.execute(
            text("""
                INSERT INTO listing_sources(id,source_type,platform,name)
                VALUES (gen_random_uuid(),'property_portal',:platform,:name)
                RETURNING id::text
            """),
            {"platform": normalized, "name": f"Portal: {normalized}"},
        ).scalar_one()

    def record_promotion(
        self,
        *,
        candidate: dict[str, Any],
        reviewer: str,
        decision: str,
        promotion_result: dict[str, Any],
        reason: str | None = None,
    ) -> None:
        import json

        result = self.session.execute(
            text("""
            WITH changed AS (
              UPDATE acquisition_items SET review_status=:decision,
                core_listing_id=COALESCE(
                  CAST(:listing_id AS uuid),core_listing_id
                ),updated_at=now()
              WHERE id=CAST(:item AS uuid) AND latest_revision_id=CAST(:revision AS uuid)
                AND review_status='pending_review' RETURNING id
            )
            INSERT INTO acquisition_review_decisions
              (item_id,revision_id,decision,reviewer_subject,reason,promotion_result)
            SELECT id,CAST(:revision AS uuid),:decision,:reviewer,:reason,CAST(:result AS jsonb)
            FROM changed RETURNING id
        """),
            {
                "item": candidate["item_id"],
                "revision": candidate["revision_id"],
                "decision": decision,
                "reviewer": reviewer,
                "reason": reason,
                "listing_id": promotion_result.get("listing_id"),
                "result": json.dumps(promotion_result, default=str),
            },
        ).scalar_one_or_none()
        if result is None:
            raise ReviewConflictError("review state changed during promotion")

    def mark_media_promoted(self, revision_id: str) -> None:
        self.session.execute(
            text("""
            UPDATE acquisition_media SET status='promoted'
            WHERE revision_id=CAST(:revision AS uuid) AND status='staged'
        """),
            {"revision": revision_id},
        )

    def mark_listing_draft(self, listing_id: str) -> None:
        self.session.execute(
            update(Listing)
            .where(Listing.id == listing_id)
            .values(publication_status="draft", published_by=None, published_at=None)
        )

    def set_listing_type(self, listing_id: str, listing_type: str) -> None:
        self.session.execute(
            text("""
                UPDATE listings SET listing_type=:listing_type, updated_at=now()
                WHERE id=CAST(:listing_id AS uuid)
            """),
            {"listing_id": listing_id, "listing_type": listing_type},
        )

    def mark_listing_unavailable(self, listing_id: str | None) -> bool:
        if listing_id is None:
            return False
        result = self.session.execute(
            text("""
            WITH latest AS (
              SELECT observation.* FROM listing_observations observation
              WHERE observation.listing_id=CAST(:listing AS uuid)
              ORDER BY observed_at DESC,created_at DESC,id DESC LIMIT 1
            ), history AS (
              INSERT INTO listing_observations(
                id,listing_id,observed_at,asking_rent,currency,available_from,
                availability_text,max_occupants,status,
                bedrooms,bathrooms,area_sqft,floor,unit_number,furnishing,lease_term,
                listing_url,title,description,normalization_rule_set_version,
                source_provenance,normalization_metadata
              )
              SELECT gen_random_uuid(),CAST(:listing AS uuid),now(),asking_rent,currency,
                available_from,availability_text,max_occupants,'unavailable',
                bedrooms,bathrooms,area_sqft,floor,
                unit_number,furnishing,lease_term,listing_url,title,description,
                normalization_rule_set_version,source_provenance,normalization_metadata
              FROM latest RETURNING id
            )
            UPDATE listings SET status='unavailable',updated_at=now()
            WHERE id=CAST(:listing AS uuid)
              AND EXISTS (SELECT 1 FROM history)
        """),
            {"listing": listing_id},
        )
        return result.rowcount == 1

    def list_listing_drafts(self, limit: int = 100) -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in self.session.execute(
                text("""
            SELECT l.id::text, l.external_listing_id, l.source_url, l.status,
                   l.publication_status, l.manual_locked_fields, l.created_at, l.updated_at,
                   o.title, o.description, o.asking_rent, o.currency, o.available_from,
                   o.availability_text, o.max_occupants
            FROM listings l
            LEFT JOIN LATERAL (
              SELECT title,description,asking_rent,currency,available_from,
                     availability_text,max_occupants
              FROM listing_observations WHERE listing_id=l.id
              ORDER BY observed_at DESC,created_at DESC,id DESC LIMIT 1
            ) o ON true
            WHERE l.publication_status='draft'
            ORDER BY l.updated_at DESC,l.id LIMIT :limit
        """),
                {"limit": limit},
            ).mappings()
        ]

    def list_core_listings(
        self,
        *,
        publication_status: str | None = None,
        listing_status: str | None = None,
        source_id: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in self.session.execute(
                text("""
            SELECT l.id::text, l.external_listing_id, l.source_url,
                   l.listing_type, l.status, l.publication_status,
                   l.published_by, l.published_at, l.manual_locked_fields,
                   l.created_at, l.updated_at,
                   source.id::text AS source_id,
                   CASE WHEN lower(COALESCE(source.platform,'')) LIKE '%shichengzufang%'
                          OR lower(source.name) LIKE '%shichengzufang%'
                        THEN 'Shichengzufang' ELSE source.name END AS source_name,
                   source.platform AS source_platform,
                   property.id::text AS property_id,
                   property.name AS property_name, property.address,
                   property.postal_code, property.property_type,
                   property.latitude, property.longitude,
                   unit.unit_number, unit.floor,
                   observation.title, observation.description,
                   observation.asking_rent, observation.currency,
                   observation.available_from, observation.availability_text,
                   observation.max_occupants, observation.bedrooms,
                   observation.bathrooms, observation.area_sqft,
                   observation.furnishing, observation.lease_term,
                   observation.normalization_metadata, observation.observed_at,
                   COALESCE((
                     SELECT jsonb_agg(jsonb_build_object(
                       'id', media.id::text, 'source_url', media.source_url,
                       'bucket', media.bucket, 'object_path', media.object_path,
                       'byte_size', media.byte_size, 'mime_type', media.mime_type,
                       'position', media.position
                     ) ORDER BY media.position, media.id)
                     FROM listing_media media WHERE media.listing_id=l.id
                   ), '[]'::jsonb) AS media
            FROM listings l
            JOIN listing_sources source ON source.id=l.source_id
            LEFT JOIN units unit ON unit.id=l.unit_id
            LEFT JOIN properties property ON property.id=unit.property_id
            LEFT JOIN LATERAL (
              SELECT title, description, asking_rent, currency, available_from,
                     availability_text, max_occupants,
                     bedrooms, bathrooms, area_sqft, furnishing, lease_term,
                     normalization_metadata, observed_at
              FROM listing_observations WHERE listing_id=l.id
              ORDER BY observed_at DESC, created_at DESC, id DESC LIMIT 1
            ) observation ON true
            WHERE (CAST(:publication_status AS text) IS NULL
                   OR l.publication_status=CAST(:publication_status AS text))
              AND (CAST(:listing_status AS text) IS NULL
                   OR l.status=CAST(:listing_status AS text))
              AND (CAST(:source_id AS uuid) IS NULL
                   OR l.source_id=CAST(:source_id AS uuid))
            ORDER BY l.updated_at DESC, l.id
            LIMIT :limit
        """),
                {
                    "publication_status": publication_status,
                    "listing_status": listing_status,
                    "source_id": source_id,
                    "limit": limit,
                },
            ).mappings()
        ]

    def update_core_listing(
        self,
        listing_id: str,
        *,
        actor: str,
        reason: str,
        changes: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Append an administrator observation and update canonical lifecycle fields."""
        import json

        before = self._core_listing_snapshot(listing_id, for_update=True)
        if before is None:
            return None
        observation_fields = {
            "title",
            "description",
            "asking_rent",
            "currency",
            "available_from",
            "availability_text",
            "max_occupants",
            "bedrooms",
            "bathrooms",
            "area_sqft",
            "furnishing",
            "lease_term",
            "status",
            "unit_number",
            "floor",
        }
        latest = (
            self.session.execute(
                text("""
                SELECT asking_rent,currency,available_from,availability_text,
                       max_occupants,status,bedrooms,bathrooms,
                       area_sqft,floor,unit_number,furnishing,lease_term,listing_url,
                       title,description,normalization_rule_set_version,
                       source_provenance,normalization_metadata
                FROM listing_observations
                WHERE listing_id=CAST(:listing AS uuid)
                ORDER BY observed_at DESC,created_at DESC,id DESC LIMIT 1
            """),
                {"listing": listing_id},
            )
            .mappings()
            .one_or_none()
        )
        values = dict(latest or {})
        for field in observation_fields & changes.keys():
            values[field] = changes[field]
        metadata = dict(values.get("normalization_metadata") or {})
        metadata["administrator_override"] = {
            "actor": actor,
            "reason": reason,
            "fields": sorted(changes),
        }
        values["normalization_metadata"] = json.dumps(metadata, default=str)
        values["normalization_rule_set_version"] = (
            values.get("normalization_rule_set_version") or "admin-v1"
        )
        values["source_provenance"] = values.get("source_provenance") or "approved"
        self.session.execute(
            text("""
                INSERT INTO listing_observations
                  (id,listing_id,observed_at,asking_rent,currency,available_from,
                   availability_text,max_occupants,status,
                   bedrooms,bathrooms,area_sqft,floor,unit_number,furnishing,lease_term,
                   listing_url,title,description,normalization_rule_set_version,
                   source_provenance,normalization_metadata)
                VALUES
                  (gen_random_uuid(),CAST(:listing AS uuid),now(),:asking_rent,:currency,
                   :available_from,:availability_text,:max_occupants,:status,
                   :bedrooms,:bathrooms,:area_sqft,:floor,
                   :unit_number,:furnishing,:lease_term,:listing_url,:title,:description,
                   :rule_set,:provenance,CAST(:metadata AS jsonb))
            """),
            {
                "listing": listing_id,
                "asking_rent": values.get("asking_rent"),
                "currency": values.get("currency"),
                "available_from": values.get("available_from"),
                "availability_text": values.get("availability_text"),
                "max_occupants": values.get("max_occupants"),
                "status": values.get("status"),
                "bedrooms": values.get("bedrooms"),
                "bathrooms": values.get("bathrooms"),
                "area_sqft": values.get("area_sqft"),
                "floor": values.get("floor"),
                "unit_number": values.get("unit_number"),
                "furnishing": values.get("furnishing"),
                "lease_term": values.get("lease_term"),
                "listing_url": values.get("listing_url"),
                "title": values.get("title"),
                "description": values.get("description"),
                "rule_set": values.get("normalization_rule_set_version"),
                "provenance": values.get("source_provenance"),
                "metadata": values["normalization_metadata"],
            },
        )
        listing_values = {
            key: changes[key]
            for key in (
                "listing_type",
                "status",
                "publication_status",
                "asking_rent",
                "currency",
                "available_from",
            )
            if key in changes
        }
        if listing_values:
            assignments = ",".join(f"{key}=:{key}" for key in listing_values)
            self.session.execute(
                text(
                    f"UPDATE listings SET {assignments},updated_at=now() "
                    "WHERE id=CAST(:listing AS uuid)"
                ),
                {"listing": listing_id, **listing_values},
            )
        identity_fields = {
            "property_name",
            "address",
            "postal_code",
            "property_type",
            "unit_number",
            "floor",
        }
        if identity_fields & changes.keys():
            identity = (
                self.session.execute(
                    text("""
                    SELECT p.id::text AS property_id,p.name AS property_name,p.address,
                           p.postal_code,p.property_type,p.latitude,p.longitude,
                           u.id::text AS unit_id,u.unit_number,u.floor,u.bedrooms,
                           u.bathrooms,u.area_sqft
                    FROM listings l JOIN units u ON u.id=l.unit_id
                    JOIN properties p ON p.id=u.property_id
                    WHERE l.id=CAST(:listing AS uuid)
                """),
                    {"listing": listing_id},
                )
                .mappings()
                .one_or_none()
            )
            if identity is not None:
                old_unit_id = identity["unit_id"]
                old_property_id = identity["property_id"]
                new_property_id = self.session.execute(
                    text("""
                        INSERT INTO properties
                          (id,name,address,postal_code,property_type,latitude,longitude)
                        VALUES
                          (gen_random_uuid(),:name,:address,:postal_code,:property_type,
                           :latitude,:longitude) RETURNING id::text
                    """),
                    {
                        "name": changes.get("property_name", identity["property_name"]),
                        "address": changes.get("address", identity["address"]),
                        "postal_code": changes.get(
                            "postal_code", identity["postal_code"]
                        ),
                        "property_type": changes.get(
                            "property_type", identity["property_type"]
                        ),
                        "latitude": None,
                        "longitude": None,
                    },
                ).scalar_one()
                new_unit_id = self.session.execute(
                    text("""
                        INSERT INTO units
                          (id,property_id,unit_number,floor,bedrooms,bathrooms,area_sqft)
                        VALUES
                          (gen_random_uuid(),CAST(:property AS uuid),:unit_number,:floor,
                           :bedrooms,:bathrooms,:area_sqft) RETURNING id::text
                    """),
                    {
                        "property": new_property_id,
                        "unit_number": changes.get(
                            "unit_number", identity["unit_number"]
                        ),
                        "floor": changes.get("floor", identity["floor"]),
                        "bedrooms": changes.get("bedrooms", identity["bedrooms"]),
                        "bathrooms": changes.get("bathrooms", identity["bathrooms"]),
                        "area_sqft": changes.get("area_sqft", identity["area_sqft"]),
                    },
                ).scalar_one()
                self.session.execute(
                    text(
                        "UPDATE listings SET unit_id=CAST(:unit AS uuid),updated_at=now() WHERE id=CAST(:listing AS uuid)"
                    ),
                    {"unit": new_unit_id, "listing": listing_id},
                )
                self.session.execute(
                    text(
                        "DELETE FROM units WHERE id=CAST(:unit AS uuid) AND NOT EXISTS (SELECT 1 FROM listings WHERE unit_id=CAST(:unit AS uuid))"
                    ),
                    {"unit": old_unit_id},
                )
                self.session.execute(
                    text(
                        "DELETE FROM properties WHERE id=CAST(:property AS uuid) AND NOT EXISTS (SELECT 1 FROM units WHERE property_id=CAST(:property AS uuid)) AND NOT EXISTS (SELECT 1 FROM property_geo_facts WHERE property_id=CAST(:property AS uuid)) AND NOT EXISTS (SELECT 1 FROM listing_amenity_summaries WHERE property_id=CAST(:property AS uuid))"
                    ),
                    {"property": old_property_id},
                )
        after = self._core_listing_snapshot(listing_id)
        self._record_listing_admin_audit(
            listing_id=listing_id,
            action="updated",
            actor=actor,
            reason=reason,
            before=before,
            after=after,
        )
        from api.services.public_enrichment import enqueue_listing

        enqueue_listing(self.session, UUID(listing_id))
        return after

    def delete_core_listing(
        self, listing_id: str, *, actor: str, reason: str
    ) -> dict[str, Any] | None:
        """Permanently remove canonical rows while retaining acquisition evidence/audit."""
        before = self._core_listing_snapshot(listing_id, for_update=True)
        if before is None:
            return None
        identity = (
            self.session.execute(
                text(
                    "SELECT unit_id::text FROM listings WHERE id=CAST(:listing AS uuid)"
                ),
                {"listing": listing_id},
            )
            .mappings()
            .one()
        )
        unit_id = identity["unit_id"]
        property_id = None
        if unit_id:
            property_id = self.session.execute(
                text(
                    "SELECT property_id::text FROM units WHERE id=CAST(:unit AS uuid)"
                ),
                {"unit": unit_id},
            ).scalar_one_or_none()
        self._record_listing_admin_audit(
            listing_id=listing_id,
            action="deleted",
            actor=actor,
            reason=reason,
            before=before,
            after=None,
        )
        self.session.execute(
            text("""
                UPDATE acquisition_items SET
                  core_listing_id=NULL,
                  match_listing_id=CASE WHEN match_listing_id=CAST(:listing AS uuid)
                                        THEN NULL ELSE match_listing_id END,
                  match_resolution=CASE WHEN match_listing_id=CAST(:listing AS uuid)
                                        THEN NULL ELSE match_resolution END,
                  match_score=CASE WHEN match_listing_id=CAST(:listing AS uuid)
                                   THEN NULL ELSE match_score END,
                  match_signals=CASE WHEN match_listing_id=CAST(:listing AS uuid)
                                     THEN NULL ELSE match_signals END,
                  updated_at=now()
                WHERE core_listing_id=CAST(:listing AS uuid)
                   OR match_listing_id=CAST(:listing AS uuid)
            """),
            {"listing": listing_id},
        )
        self.session.execute(
            text("DELETE FROM shortlists WHERE listing_id=CAST(:listing AS uuid)"),
            {"listing": listing_id},
        )
        self.session.execute(
            text("DELETE FROM listing_media WHERE listing_id=CAST(:listing AS uuid)"),
            {"listing": listing_id},
        )
        self.session.execute(text("SET LOCAL app.admin_hard_delete = 'on'"))
        self.session.execute(
            text(
                "DELETE FROM listing_observations WHERE listing_id=CAST(:listing AS uuid)"
            ),
            {"listing": listing_id},
        )
        self.session.execute(
            text("DELETE FROM listings WHERE id=CAST(:listing AS uuid)"),
            {"listing": listing_id},
        )
        if unit_id:
            self.session.execute(
                text("""
                    DELETE FROM units WHERE id=CAST(:unit AS uuid)
                    AND NOT EXISTS (SELECT 1 FROM listings WHERE unit_id=CAST(:unit AS uuid))
                """),
                {"unit": unit_id},
            )
        if property_id:
            self.session.execute(
                text("""
                    DELETE FROM properties WHERE id=CAST(:property AS uuid)
                    AND NOT EXISTS (SELECT 1 FROM units WHERE property_id=CAST(:property AS uuid))
                """),
                {"property": property_id},
            )
        return before

    def _core_listing_snapshot(
        self, listing_id: str, *, for_update: bool = False
    ) -> dict[str, Any] | None:
        suffix = " FOR UPDATE OF l" if for_update else ""
        row = self.session.execute(
            text(
                """
                SELECT jsonb_build_object(
                  'id',l.id::text,'external_listing_id',l.external_listing_id,
                  'source_url',l.source_url,'listing_type',l.listing_type,
                  'status',l.status,'publication_status',l.publication_status,
                  'asking_rent',l.asking_rent,'currency',l.currency,
                  'available_from',l.available_from,'unit_id',l.unit_id::text,
                  'property',(
                    SELECT jsonb_build_object('name',p.name,'address',p.address,
                      'postal_code',p.postal_code,'property_type',p.property_type,
                      'unit_number',u.unit_number,'floor',u.floor)
                    FROM units u JOIN properties p ON p.id=u.property_id WHERE u.id=l.unit_id
                  ),
                  'observation',(
                    SELECT to_jsonb(o) - 'raw_inline_payload'
                    FROM listing_observations o WHERE o.listing_id=l.id
                    ORDER BY o.observed_at DESC,o.created_at DESC,o.id DESC LIMIT 1
                  )
                ) AS snapshot
                FROM listings l WHERE l.id=CAST(:listing AS uuid)
            """
                + suffix
            ),
            {"listing": listing_id},
        ).scalar_one_or_none()
        return dict(row) if row is not None else None

    def _record_listing_admin_audit(
        self,
        *,
        listing_id: str,
        action: str,
        actor: str,
        reason: str,
        before: dict[str, Any],
        after: dict[str, Any] | None,
    ) -> None:
        import json

        self.session.execute(
            text("""
                INSERT INTO listing_admin_audit
                  (id,listing_id,action,actor_subject,reason,before_snapshot,after_snapshot)
                VALUES
                  (gen_random_uuid(),CAST(:listing AS uuid),:action,:actor,:reason,
                   CAST(:before AS jsonb),CAST(:after AS jsonb))
            """),
            {
                "listing": listing_id,
                "action": action,
                "actor": actor,
                "reason": reason,
                "before": json.dumps(before, default=str),
                "after": json.dumps(after, default=str) if after is not None else None,
            },
        )

    def publish_listing(self, listing_id: str, publisher: str) -> dict[str, Any] | None:
        listing = self.session.scalar(
            select(Listing).where(Listing.id == listing_id).with_for_update()
        )
        if listing is None or listing.publication_status != "draft":
            return None
        listing.publication_status = "published"
        listing.published_by = publisher
        listing.published_at = datetime.now(UTC)
        self.session.flush()
        from api.services.public_enrichment import enqueue_listing

        enqueue_listing(self.session, listing.id)
        return {
            "id": str(listing.id),
            "publication_status": listing.publication_status,
            "published_by": listing.published_by,
            "published_at": listing.published_at,
        }

    def list_listing_admin_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in self.session.execute(
                text("""
                    SELECT id::text,listing_id::text,action,actor_subject,reason,
                           before_snapshot,after_snapshot,created_at
                    FROM listing_admin_audit
                    ORDER BY created_at DESC,id DESC LIMIT :limit
                """),
                {"limit": limit},
            ).mappings()
        ]

    def record_import_failure(self, item_id: str, reviewer: str, detail: str) -> bool:
        import json

        result = self.session.execute(
            text("""
            WITH changed AS (
              UPDATE acquisition_items SET review_status='import_failed', updated_at=now()
              WHERE id=CAST(:item AS uuid) AND review_status='pending_review'
              RETURNING id,latest_revision_id
            )
            INSERT INTO acquisition_review_decisions
              (item_id,revision_id,decision,reviewer_subject,reason,promotion_result)
            SELECT id,latest_revision_id,'import_failed',:reviewer,:reason,CAST(:result AS jsonb)
            FROM changed RETURNING id
        """),
            {
                "item": item_id,
                "reviewer": reviewer,
                "reason": detail[:1000],
                "result": json.dumps({"error": detail[:1000]}),
            },
        ).scalar_one_or_none()
        return result is not None

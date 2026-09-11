from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from api.acquisition.domain import ClaimedJob, JobParameters, SourceSnapshot
from api.persistence.models import Listing


class ReviewConflictError(RuntimeError):
    pass


class AcquisitionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_source(self, *, name: str, adapter_key: str, allowed_domain: str, configuration: dict[str, Any], enabled: bool) -> dict[str, Any]:
        row = self.session.execute(text("""
            INSERT INTO acquisition_sources(name, adapter_key, allowed_domain, configuration, enabled)
            VALUES (:name, :adapter_key, :domain, CAST(:configuration AS jsonb), :enabled)
            RETURNING id::text, name, adapter_key, allowed_domain, configuration, enabled, created_at
        """), {"name": name, "adapter_key": adapter_key, "domain": allowed_domain, "configuration": __import__("json").dumps(configuration), "enabled": enabled}).mappings().one()
        return dict(row)

    def list_sources(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self.session.execute(text("SELECT id::text, name, adapter_key, allowed_domain, configuration, enabled, created_at FROM acquisition_sources ORDER BY created_at, id")).mappings()]

    def create_job(self, *, source_id: str, requested_by: str, snapshot: SourceSnapshot, parameters: JobParameters) -> dict[str, Any]:
        import json
        row = self.session.execute(text("""
            INSERT INTO acquisition_jobs(source_id, requested_by, source_snapshot, parameters)
            SELECT id, :requested_by, CAST(:snapshot AS jsonb), CAST(:parameters AS jsonb)
            FROM acquisition_sources WHERE id = CAST(:source_id AS uuid) AND enabled
            RETURNING id::text, source_id::text, requested_by, status, source_snapshot, parameters, checkpoint, created_at
        """), {"source_id": source_id, "requested_by": requested_by, "snapshot": json.dumps(snapshot.model_dump(mode="json")), "parameters": json.dumps(parameters.model_dump(mode="json"))}).mappings().one_or_none()
        if row is None:
            raise LookupError("enabled source not found")
        self.add_event(row["id"], "job.created", {"requested_by": requested_by})
        return dict(row)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        row = self.session.execute(text("SELECT id::text, source_id::text, requested_by, status, source_snapshot, parameters, checkpoint, lease_owner, lease_expires_at, heartbeat_at, attempt_count, last_error_code, last_error_detail, created_at, updated_at FROM acquisition_jobs WHERE id = CAST(:id AS uuid)"), {"id": job_id}).mappings().one_or_none()
        return None if row is None else dict(row)

    def list_jobs(self, *, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.session.execute(text("""
            SELECT id::text, source_id::text, requested_by, status, source_snapshot,
                   parameters, checkpoint, lease_owner, lease_expires_at, heartbeat_at,
                   attempt_count, last_error_code, last_error_detail, created_at, updated_at
            FROM acquisition_jobs
            ORDER BY created_at DESC, id DESC
            LIMIT :limit
        """), {"limit": limit}).mappings()
        return [dict(row) for row in rows]

    def list_items(
        self,
        *,
        status: str | None = None,
        job_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        rows = self.session.execute(text("""
            SELECT i.id::text, i.source_id::text, i.external_id, i.source_url, i.latest_revision_id::text,
                   i.review_status, i.review_reason, i.consecutive_missing_runs,
                   i.created_at, i.updated_at, r.parsed_payload, r.material_diff, r.observed_at,
                   r.raw_bucket, r.raw_path, r.raw_sha256, r.raw_byte_size,
                   r.raw_content_type, r.parser_version, r.ai_payload,
                   COALESCE((SELECT jsonb_agg(jsonb_build_object(
                     'id',m.id::text,'source_url',m.source_url,'position',m.position,
                     'bucket',m.bucket,'object_path',m.object_path,'sha256',m.sha256,
                     'byte_size',m.byte_size,'mime_type',m.mime_type,'status',m.status)
                     ORDER BY m.position,m.id) FROM acquisition_media m
                     WHERE m.revision_id=r.id), '[]'::jsonb) AS media,
                   COALESCE((SELECT jsonb_agg(jsonb_build_object(
                     'listing_id',l.id::text,'kind','source_external_id'))
                     FROM listing_sources ls JOIN listings l ON l.source_id=ls.id
                     WHERE ls.source_type='property_portal'
                       AND lower(ls.platform)=lower(s.allowed_domain)
                       AND l.external_listing_id=i.external_id), '[]'::jsonb) AS duplicate_hints
            FROM acquisition_items i
            JOIN acquisition_sources s ON s.id=i.source_id
            LEFT JOIN acquisition_revisions r ON r.id = i.latest_revision_id
            WHERE (CAST(:status AS text) IS NULL OR i.review_status = :status)
              AND (
                CAST(:job_id AS uuid) IS NULL
                OR EXISTS (
                  SELECT 1 FROM acquisition_job_events event
                  JOIN acquisition_jobs job
                    ON job.id=event.job_id AND job.source_id=i.source_id
                  WHERE event.job_id=CAST(:job_id AS uuid)
                    AND event.event_type IN ('item.accepted','item.unchanged')
                    AND event.payload->>'external_id'=i.external_id
                )
              )
            ORDER BY i.updated_at DESC, i.id LIMIT :limit
        """), {"status": status, "job_id": job_id, "limit": limit}).mappings()
        return [dict(row) for row in rows]

    def claim_job(self, *, worker_id: str, lease_seconds: int) -> ClaimedJob | None:
        now = datetime.now(UTC)
        row = self.session.execute(text("""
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
        """), {"now": now, "expires": now + timedelta(seconds=lease_seconds), "worker": worker_id}).mappings().one_or_none()
        if row is None:
            return None
        self.add_event(row["id"], "job.claimed", {"worker_id": worker_id})
        return ClaimedJob(id=row["id"], source_id=row["source_id"], snapshot=SourceSnapshot.model_validate(row["source_snapshot"]), parameters=JobParameters.model_validate(row["parameters"]), checkpoint=row["checkpoint"], lease_owner=row["lease_owner"], lease_expires_at=row["lease_expires_at"])

    def heartbeat(self, job_id: str, worker_id: str, lease_seconds: int, checkpoint: dict[str, Any]) -> bool:
        import json
        now = datetime.now(UTC)
        result = self.session.execute(text("""
            UPDATE acquisition_jobs SET heartbeat_at=:now, lease_expires_at=:expires,
              checkpoint=CAST(:checkpoint AS jsonb), updated_at=:now
            WHERE id=CAST(:id AS uuid) AND status='running' AND lease_owner=:worker AND lease_expires_at >= :now
        """), {"id": job_id, "worker": worker_id, "now": now, "expires": now + timedelta(seconds=lease_seconds), "checkpoint": json.dumps(checkpoint)})
        return result.rowcount == 1

    def transition(self, job_id: str, worker_id: str, status: str, *, code: str | None = None, detail: str | None = None) -> None:
        if status == "completed":
            self._record_comparable_run_omissions(job_id)
        completed = datetime.now(UTC) if status == "completed" else None
        result = self.session.execute(text("""
            UPDATE acquisition_jobs SET status=:status, last_error_code=:code, last_error_detail=:detail,
              completed_at=:completed, lease_owner=NULL, lease_expires_at=NULL, updated_at=now()
            WHERE id=CAST(:id AS uuid) AND lease_owner=:worker
        """), {"id": job_id, "worker": worker_id, "status": status, "code": code, "detail": detail, "completed": completed})
        if result.rowcount != 1:
            raise RuntimeError("job lease was lost")
        self.add_event(job_id, f"job.{status}", {"code": code, "detail": detail})

    def _record_comparable_run_omissions(self, job_id: str) -> None:
        """Create review work only after two comparable completed-run omissions."""
        result = self.session.execute(text("""
            WITH current_job AS (
              SELECT id,source_id,source_snapshot,parameters,checkpoint,created_at
              FROM acquisition_jobs WHERE id=CAST(:job AS uuid)
                AND checkpoint->>'coverage_complete'='true'
            ), comparable AS (
              SELECT prior.id FROM acquisition_jobs prior,current_job current
              WHERE prior.source_id=current.source_id AND prior.status='completed'
                AND prior.source_snapshot=current.source_snapshot
                AND prior.parameters=current.parameters
                AND prior.checkpoint->>'coverage_complete'='true'
                AND prior.created_at < current.created_at
              ORDER BY prior.created_at DESC,prior.id DESC LIMIT 1
            )
            UPDATE acquisition_items item SET
              consecutive_missing_runs=item.consecutive_missing_runs+1,
              review_status=CASE
                WHEN item.consecutive_missing_runs+1 >= 2
                  AND item.review_status='approved' THEN 'pending_review'
                ELSE item.review_status END,
              review_reason=CASE
                WHEN item.consecutive_missing_runs+1 >= 2
                  AND item.review_status='approved' THEN 'suspected_unavailable'
                ELSE item.review_reason END,
              updated_at=now()
            FROM current_job
            WHERE EXISTS (SELECT 1 FROM comparable)
              AND item.source_id=current_job.source_id
              AND item.last_seen_job_id<>current_job.id
        """), {"job": job_id})
        if result.rowcount:
            self.add_event(job_id, "items.omitted", {"count": result.rowcount})

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    def control_job(self, job_id: str, action: str) -> bool:
        mapping = {"pause": ("paused", ("queued", "running", "retryable")), "resume": ("queued", ("paused",)), "cancel": ("cancelled", ("queued", "running", "paused", "retryable"))}
        target, allowed = mapping[action]
        result = self.session.execute(text("UPDATE acquisition_jobs SET status=:target, lease_owner=NULL, lease_expires_at=NULL, updated_at=now() WHERE id=CAST(:id AS uuid) AND status = ANY(:allowed)"), {"id": job_id, "target": target, "allowed": list(allowed)})
        if result.rowcount:
            self.add_event(job_id, f"job.{action}d", {})
        return result.rowcount == 1

    def add_event(self, job_id: str, event_type: str, payload: dict[str, Any]) -> None:
        import json
        self.session.execute(text("INSERT INTO acquisition_job_events(job_id,event_type,payload) VALUES (CAST(:job AS uuid),:type,CAST(:payload AS jsonb))"), {"job": job_id, "type": event_type, "payload": json.dumps(payload)})

    def latest_payload(self, source_id: str, external_id: str) -> dict[str, Any] | None:
        value = self.session.execute(text("""
            SELECT r.parsed_payload FROM acquisition_items i
            JOIN acquisition_revisions r ON r.id=i.latest_revision_id
            WHERE i.source_id=CAST(:source AS uuid) AND i.external_id=:external
        """), {"source": source_id, "external": external_id}).scalar_one_or_none()
        return value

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
        item_id = self.session.execute(text("""
            INSERT INTO acquisition_items(source_id,external_id,source_url,last_seen_job_id)
            VALUES (CAST(:source AS uuid),:external,:url,CAST(:job AS uuid))
            ON CONFLICT (source_id,external_id) DO UPDATE SET source_url=EXCLUDED.source_url,
              last_seen_job_id=EXCLUDED.last_seen_job_id, consecutive_missing_runs=0,
              review_status=CASE WHEN acquisition_items.review_reason='suspected_unavailable'
                THEN 'approved' ELSE acquisition_items.review_status END,
              review_reason=CASE WHEN acquisition_items.review_reason='suspected_unavailable'
                THEN NULL ELSE acquisition_items.review_reason END,
              updated_at=now()
            RETURNING id::text
        """), {"source": source_id, "external": external_id, "url": source_url, "job": job_id}).scalar_one()
        revision = self.session.execute(text("""
            INSERT INTO acquisition_revisions(item_id,job_id,source_url,observed_at,raw_bucket,raw_path,
              raw_sha256,raw_byte_size,raw_content_type,parser_version,parsed_payload,material_diff)
            VALUES (CAST(:item AS uuid),CAST(:job AS uuid),:url,:observed,:bucket,:path,:sha,:size,:ctype,
              :parser,CAST(:parsed AS jsonb),CAST(:diff AS jsonb))
            ON CONFLICT (item_id,raw_sha256,parser_version) DO NOTHING RETURNING id::text
        """), {"item": item_id, "job": job_id, "url": source_url, "observed": observed_at, "bucket": raw.bucket, "path": raw.path, "sha": raw.sha256, "size": raw.byte_size, "ctype": raw.content_type, "parser": parser_version, "parsed": json.dumps(parsed_payload, default=str), "diff": json.dumps(diff, default=str)}).scalar_one_or_none()
        if revision is None:
            return item_id, False
        for media_url, position, stored in media:
            self.session.execute(text("""
                INSERT INTO acquisition_media(revision_id,source_url,position,bucket,object_path,sha256,byte_size,mime_type)
                VALUES (CAST(:revision AS uuid),:url,:position,:bucket,:path,:sha,:size,:mime)
            """), {"revision": revision, "url": media_url, "position": position, "bucket": stored.bucket, "path": stored.path, "sha": stored.sha256, "size": stored.byte_size, "mime": stored.content_type})
        if contact_payload and any(contact_payload.values()):
            self.session.execute(text("INSERT INTO acquisition_contacts(revision_id,contact_payload) VALUES(CAST(:revision AS uuid),CAST(:payload AS jsonb))"), {"revision": revision, "payload": json.dumps(contact_payload)})
        # Technical-only revisions remain audit history without review noise.
        self.session.execute(text("""
            UPDATE acquisition_items SET latest_revision_id=CAST(:revision AS uuid),
              review_status=CASE WHEN CAST(:material AS boolean) THEN 'pending_review' ELSE review_status END,
              review_reason=CASE WHEN CAST(:material AS boolean) THEN 'material_change' ELSE NULL END,
              updated_at=now() WHERE id=CAST(:item AS uuid)
        """), {"revision": revision, "item": item_id, "material": bool(diff)})
        return item_id, True

    def reject_item(self, item_id: str, revision_id: str | None, reviewer: str, reason: str) -> bool:
        result = self.session.execute(text("""
            WITH changed AS (
              UPDATE acquisition_items SET review_status='rejected', updated_at=now()
              WHERE id=CAST(:item AS uuid)
                AND (CAST(:revision AS uuid) IS NULL OR latest_revision_id=CAST(:revision AS uuid))
                AND review_status='pending_review' RETURNING id,latest_revision_id
            )
            INSERT INTO acquisition_review_decisions(item_id,revision_id,decision,reviewer_subject,reason)
            SELECT id,latest_revision_id,'rejected',:reviewer,:reason FROM changed RETURNING id
        """), {"item": item_id, "revision": revision_id, "reviewer": reviewer, "reason": reason}).scalar_one_or_none()
        return result is not None

    def review_candidate(self, item_id: str, revision_id: str | None = None) -> dict[str, Any]:
        """Lock and return exactly the latest pending revision without contact data."""
        row = self.session.execute(text("""
            SELECT i.id::text AS item_id, i.external_id, i.latest_revision_id::text AS revision_id,
                   i.source_url, i.review_reason, s.allowed_domain, r.observed_at, r.parsed_payload,
                   r.raw_bucket,r.raw_path,r.raw_sha256,r.raw_byte_size,r.raw_content_type,
                   ls.id::text AS listing_source_id,l.id::text AS core_listing_id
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
            FOR UPDATE OF i
        """), {"item": item_id, "revision": revision_id}).mappings().one_or_none()
        if row is None:
            raise ReviewConflictError("item is not pending at the requested revision")
        result = dict(row)
        if result["listing_source_id"] is None:
            result["listing_source_id"] = self.ensure_portal_listing_source(
                result["allowed_domain"]
            )
        result["media"] = [dict(media) for media in self.session.execute(text("""
            SELECT id::text, source_url, position, bucket, object_path, sha256,
                   byte_size, mime_type, status
            FROM acquisition_media WHERE revision_id=CAST(:revision AS uuid)
            ORDER BY position, id
        """), {"revision": result["revision_id"]}).mappings()]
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
        result = self.session.execute(text("""
            WITH changed AS (
              UPDATE acquisition_items SET review_status=:decision, updated_at=now()
              WHERE id=CAST(:item AS uuid) AND latest_revision_id=CAST(:revision AS uuid)
                AND review_status='pending_review' RETURNING id
            )
            INSERT INTO acquisition_review_decisions
              (item_id,revision_id,decision,reviewer_subject,reason,promotion_result)
            SELECT id,CAST(:revision AS uuid),:decision,:reviewer,:reason,CAST(:result AS jsonb)
            FROM changed RETURNING id
        """), {
            "item": candidate["item_id"], "revision": candidate["revision_id"],
            "decision": decision, "reviewer": reviewer, "reason": reason,
            "result": json.dumps(promotion_result, default=str),
        }).scalar_one_or_none()
        if result is None:
            raise ReviewConflictError("review state changed during promotion")

    def mark_media_promoted(self, revision_id: str) -> None:
        self.session.execute(text("""
            UPDATE acquisition_media SET status='promoted'
            WHERE revision_id=CAST(:revision AS uuid) AND status='staged'
        """), {"revision": revision_id})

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

    def list_listing_drafts(self, limit: int = 100) -> list[dict[str, Any]]:
        return [dict(row) for row in self.session.execute(text("""
            SELECT l.id::text, l.external_listing_id, l.source_url, l.status,
                   l.publication_status, l.manual_locked_fields, l.created_at, l.updated_at,
                   o.title, o.description, o.asking_rent, o.currency, o.available_from
            FROM listings l
            LEFT JOIN LATERAL (
              SELECT title,description,asking_rent,currency,available_from
              FROM listing_observations WHERE listing_id=l.id
              ORDER BY observed_at DESC,created_at DESC,id DESC LIMIT 1
            ) o ON true
            WHERE l.publication_status='draft'
            ORDER BY l.updated_at DESC,l.id LIMIT :limit
        """), {"limit": limit}).mappings()]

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
        return {"id": str(listing.id), "publication_status": listing.publication_status, "published_by": listing.published_by, "published_at": listing.published_at}

    def record_import_failure(self, item_id: str, reviewer: str, detail: str) -> bool:
        import json
        result = self.session.execute(text("""
            WITH changed AS (
              UPDATE acquisition_items SET review_status='import_failed', updated_at=now()
              WHERE id=CAST(:item AS uuid) AND review_status='pending_review'
              RETURNING id,latest_revision_id
            )
            INSERT INTO acquisition_review_decisions
              (item_id,revision_id,decision,reviewer_subject,reason,promotion_result)
            SELECT id,latest_revision_id,'import_failed',:reviewer,:reason,CAST(:result AS jsonb)
            FROM changed RETURNING id
        """), {
            "item": item_id,
            "reviewer": reviewer,
            "reason": detail[:1000],
            "result": json.dumps({"error": detail[:1000]}),
        }).scalar_one_or_none()
        return result is not None

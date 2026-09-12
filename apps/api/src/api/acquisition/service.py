import hashlib
import re
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime

from api.acquisition.adapters.base import SiteAdapter
from api.acquisition.domain import AcquisitionError, ClaimedJob, JobMode, material_diff
from api.acquisition.executors import Executor
from api.acquisition.media_filter import ListingImageFilter
from api.acquisition.repository import AcquisitionRepository
from api.acquisition.storage import ObjectStorage
from api.domain.normalization import (
    NormalizeListingRequest,
    OverallOutcome,
    RawArea,
    RawListingFields,
    RawRent,
)
from api.services.listings import promote_listing_media
from api.services.normalization import normalize_single_listing

ROOM_PATTERN = re.compile(
    r"单间|普通房|主人房|床位|搭房|合租|common\s+room|master\s+room|room\s+for\s+rent",
    re.IGNORECASE,
)
WHOLE_UNIT_PATTERN = re.compile(r"整套|整租|whole\s+unit|entire\s+unit", re.IGNORECASE)


def acquisition_listing_type(payload: dict[str, object]) -> str:
    text = " ".join(
        str(payload.get(field) or "") for field in ("room_type", "title", "description")
    )
    if ROOM_PATTERN.search(text) and not WHOLE_UNIT_PATTERN.search(text):
        return "room"
    return "whole_unit"


class AcquisitionRunner:
    def __init__(
        self,
        repository: AcquisitionRepository,
        adapter: SiteAdapter,
        executor: Executor,
        storage: ObjectStorage,
        *,
        bucket: str,
        lease_seconds: int,
        sleep: Callable[[float], None] = time.sleep,
        image_filter: ListingImageFilter | None = None,
    ) -> None:
        self.repository = repository
        self.adapter = adapter
        self.executor = executor
        self.storage = storage
        self.bucket = bucket
        self.lease_seconds = lease_seconds
        self.sleep = sleep
        self.image_filter = image_filter or ListingImageFilter()

    def execute(self, job: ClaimedJob) -> None:
        self.adapter.validate_snapshot(job.snapshot)
        checkpoint = dict(job.checkpoint)
        processed = set(checkpoint.get("processed_urls", []))
        page_url = checkpoint.get("next_page_url") or job.snapshot.start_url
        page_count = int(checkpoint.get("page_count", 0))
        item_count = int(checkpoint.get("item_count", 0))
        filtered_out_count = int(checkpoint.get("filtered_out_count", 0))
        missing_published_at_count = int(
            checkpoint.get("missing_published_at_count", 0)
        )
        media_kept_count = int(checkpoint.get("media_kept_count", 0))
        media_filtered_count = int(checkpoint.get("media_filtered_count", 0))
        media_filter_reasons = Counter(checkpoint.get("media_filter_reasons") or {})
        page_fully_processed = False
        visited_pages = set(checkpoint.get("visited_pages", []))
        while (
            page_url
            and page_url not in visited_pages
            and (
                job.parameters.page_limit is None
                or page_count < job.parameters.page_limit
            )
            and (
                job.parameters.item_limit is None
                or item_count < job.parameters.item_limit
            )
        ):
            visited_pages.add(page_url)
            page = self.executor.fetch(self.adapter.validate_url(page_url))
            discovery = self.adapter.discover(page.text, page_url)
            page_count += 1
            page_fully_processed = True
            for detail_url in discovery.listing_urls:
                if detail_url in processed:
                    continue
                if (
                    job.parameters.item_limit is not None
                    and item_count >= job.parameters.item_limit
                ):
                    page_fully_processed = False
                    continue
                self.sleep(job.parameters.request_interval_ms / 1000)
                response = self.executor.fetch(self.adapter.validate_url(detail_url))
                raw_hash = hashlib.sha256(response.content).hexdigest()
                raw = self.storage.put(
                    bucket=self.bucket,
                    path=f"raw/{raw_hash}.html",
                    content=response.content,
                    content_type="text/html",
                )
                detail = self.adapter.extract(response.text, detail_url)
                if detail.source_published_at is None:
                    missing_published_at_count += 1
                elif job.parameters.mode == JobMode.INCREMENTAL and (
                    (
                        job.parameters.published_from is not None
                        and detail.source_published_at < job.parameters.published_from
                    )
                    or (
                        job.parameters.published_to is not None
                        and detail.source_published_at >= job.parameters.published_to
                    )
                ):
                    processed.add(detail_url)
                    filtered_out_count += 1
                    checkpoint = {
                        "processed_urls": sorted(processed),
                        "visited_pages": sorted(visited_pages),
                        "page_count": page_count,
                        "item_count": item_count,
                        "filtered_out_count": filtered_out_count,
                        "missing_published_at_count": missing_published_at_count,
                        "media_kept_count": media_kept_count,
                        "media_filtered_count": media_filtered_count,
                        "media_filter_reasons": dict(media_filter_reasons),
                        "next_page_url": page_url,
                    }
                    if not self.repository.heartbeat(
                        job.id, job.lease_owner, self.lease_seconds, checkpoint
                    ):
                        self.repository.rollback()
                        raise AcquisitionError(
                            "WORKER.LEASE_EXPIRED", "job lease expired"
                        )
                    self.repository.add_event(
                        job.id,
                        "item.outside_publication_window",
                        {
                            "external_id": detail.external_id,
                            "source_url": detail_url,
                            "source_published_at": detail.source_published_at.isoformat(),
                        },
                    )
                    self.repository.commit()
                    continue
                payload = detail.model_dump(mode="json", exclude={"contact", "images"})
                diff = material_diff(
                    self.repository.latest_payload(job.source_id, detail.external_id),
                    payload,
                )
                stored_media = []
                filtered_media: list[dict[str, object]] = []
                stored_hashes: set[str] = set()
                for image in detail.images:
                    preflight = self.image_filter.preflight(image.url)
                    if not preflight.accepted:
                        media_filtered_count += 1
                        media_filter_reasons[preflight.reason or "unknown"] += 1
                        filtered_media.append(
                            {"source_url": image.url, "reason": preflight.reason}
                        )
                        continue
                    self.sleep(job.parameters.request_interval_ms / 1000)
                    fetched = self.executor.fetch(self.adapter.validate_url(image.url))
                    if not fetched.content_type.startswith("image/"):
                        raise AcquisitionError(
                            "MEDIA.INVALID_TYPE", f"non-image response for {image.url}"
                        )
                    assessment = self.image_filter.inspect(fetched.content)
                    if not assessment.accepted:
                        media_filtered_count += 1
                        media_filter_reasons[assessment.reason or "unknown"] += 1
                        filtered_media.append(
                            {
                                "source_url": image.url,
                                "reason": assessment.reason,
                                "width": assessment.width,
                                "height": assessment.height,
                            }
                        )
                        continue
                    digest = hashlib.sha256(fetched.content).hexdigest()
                    if digest in stored_hashes:
                        media_filtered_count += 1
                        media_filter_reasons["duplicate"] += 1
                        filtered_media.append(
                            {"source_url": image.url, "reason": "duplicate"}
                        )
                        continue
                    stored_hashes.add(digest)
                    extension = {
                        "image/jpeg": "jpg",
                        "image/png": "png",
                        "image/webp": "webp",
                        "image/avif": "avif",
                    }.get(fetched.content_type, "bin")
                    stored = self.storage.put(
                        bucket=self.bucket,
                        path=f"media/{digest}.{extension}",
                        content=fetched.content,
                        content_type=fetched.content_type,
                    )
                    stored_media.append((image.url, image.position, stored))
                    media_kept_count += 1
                if filtered_media:
                    self.repository.add_event(
                        job.id,
                        "media.filtered",
                        {
                            "external_id": detail.external_id,
                            "count": len(filtered_media),
                            "items": filtered_media,
                        },
                    )
                _, created = self.repository.accept_revision(
                    job_id=job.id,
                    source_id=job.source_id,
                    external_id=detail.external_id,
                    source_url=detail_url,
                    observed_at=datetime.now(UTC),
                    raw=raw,
                    parser_version=self.adapter.parser_version,
                    parsed_payload=payload,
                    diff=diff,
                    media=stored_media,
                    contact_payload=detail.contact.model_dump(mode="json"),
                )
                processed.add(detail_url)
                item_count += 1
                checkpoint = {
                    "processed_urls": sorted(processed),
                    "visited_pages": sorted(visited_pages),
                    "page_count": page_count,
                    "item_count": item_count,
                    "filtered_out_count": filtered_out_count,
                    "missing_published_at_count": missing_published_at_count,
                    "media_kept_count": media_kept_count,
                    "media_filtered_count": media_filtered_count,
                    "media_filter_reasons": dict(media_filter_reasons),
                    "next_page_url": page_url,
                }
                if not self.repository.heartbeat(
                    job.id, job.lease_owner, self.lease_seconds, checkpoint
                ):
                    self.repository.rollback()
                    raise AcquisitionError("WORKER.LEASE_EXPIRED", "job lease expired")
                self.repository.add_event(
                    job.id,
                    "item.accepted" if created else "item.unchanged",
                    {"external_id": detail.external_id, "source_url": detail_url},
                )
                self.repository.commit()
            page_url = discovery.next_page_url
            checkpoint["next_page_url"] = page_url
            if page_url:
                self.sleep(job.parameters.request_interval_ms / 1000)
        coverage_complete = page_url is None and page_fully_processed
        checkpoint.update(
            {
                "processed_urls": sorted(processed),
                "visited_pages": sorted(visited_pages),
                "page_count": page_count,
                "item_count": item_count,
                "filtered_out_count": filtered_out_count,
                "missing_published_at_count": missing_published_at_count,
                "media_kept_count": media_kept_count,
                "media_filtered_count": media_filtered_count,
                "media_filter_reasons": dict(media_filter_reasons),
                "next_page_url": page_url,
                "coverage_complete": coverage_complete,
                "coverage_termination": (
                    "source_exhausted"
                    if coverage_complete
                    else "pagination_cycle"
                    if page_url in visited_pages
                    else "bounded_or_partial"
                ),
            }
        )
        if not self.repository.heartbeat(
            job.id, job.lease_owner, self.lease_seconds, checkpoint
        ):
            self.repository.rollback()
            raise AcquisitionError("WORKER.LEASE_EXPIRED", "job lease expired")
        self.repository.transition(job.id, job.lease_owner, "completed")
        self.repository.commit()


def failure_status(error: AcquisitionError) -> str:
    if error.code in {
        "TRANSPORT.AUTH_OR_VERIFICATION",
        "ADAPTER.REQUIRED_FIELD_MISSING",
        "WORKER.LEASE_EXPIRED",
    }:
        return "paused"
    return "retryable" if error.retryable else "failed"


class PromotionService:
    """The sole reviewed boundary from isolated acquisition data to core listings."""

    def __init__(
        self,
        repository: AcquisitionRepository,
        storage: ObjectStorage | None = None,
        *,
        media_bucket: str = "listing-media",
    ) -> None:
        self.repository = repository
        self.storage = storage
        self.media_bucket = media_bucket

    def approve(
        self, item_id: str, reviewer: str, revision_id: str | None = None
    ) -> dict[str, object]:
        candidate = self.repository.review_candidate(item_id, revision_id)
        if candidate["review_reason"] == "suspected_unavailable":
            status_changed = self.repository.mark_listing_unavailable(
                candidate["core_listing_id"]
            )
            result = {
                "listing_id": candidate["core_listing_id"],
                "suspected_unavailable": True,
                "core_status_changed": status_changed,
            }
            self.repository.record_promotion(
                candidate=candidate,
                reviewer=reviewer,
                decision="approved",
                promotion_result=result,
            )
            return {
                "item_id": item_id,
                "status": "approved",
                "promotion_listing_id": candidate["core_listing_id"],
            }
        payload = candidate["parsed_payload"]
        existing_listing_id = candidate["core_listing_id"]
        external_listing_id = candidate["external_id"]
        if (
            existing_listing_id is not None
            and candidate["core_external_id"] != external_listing_id
        ):
            external_listing_id = None
        request = NormalizeListingRequest(
            source_id=candidate["listing_source_id"],
            source_provenance="approved",
            external_listing_id=external_listing_id,
            existing_listing_id=existing_listing_id,
            observed_at=candidate["observed_at"],
            fields=RawListingFields(
                property_address=payload.get("address"),
                monthly_rent_sgd=(
                    RawRent(
                        amount=payload.get("asking_rent"),
                        currency=payload.get("currency"),
                        period="monthly",
                    )
                    if payload.get("asking_rent") is not None
                    else None
                ),
                bedrooms=payload.get("bedrooms"),
                bathrooms=payload.get("bathrooms"),
                floor_area_sqft=(
                    RawArea(value=payload.get("area_sqft"), unit="sq ft")
                    if payload.get("area_sqft") is not None
                    else None
                ),
                availability_date=payload.get("available_from"),
                listing_url=candidate["source_url"],
                title=payload.get("title"),
                description=payload.get("description"),
            ),
        )
        normalized = normalize_single_listing(
            self.repository.session,
            request,
            evidence={
                "raw_storage_bucket": candidate["raw_bucket"],
                "raw_storage_path": candidate["raw_path"],
                "raw_content_sha256": candidate["raw_sha256"],
                "raw_content_type": candidate["raw_content_type"],
                "raw_byte_size": candidate["raw_byte_size"],
            },
            metadata_extensions={
                "source_details": payload.get("source_details") or {},
                "source_evidence": payload.get("evidence") or {},
            },
        )
        if (
            normalized.outcome != OverallOutcome.RECORDED
            or normalized.identity.listing_id is None
        ):
            codes = [issue.code for issue in normalized.request_issues] + [
                issue.code for issue in normalized.normalization.issues
            ]
            raise ValueError(
                "normalization rejected acquisition revision: " + ", ".join(codes)
            )
        set_listing_type = getattr(self.repository, "set_listing_type", None)
        if set_listing_type is not None:
            set_listing_type(
                str(normalized.identity.listing_id), acquisition_listing_type(payload)
            )
        promoted_media = candidate["media"]
        if self.storage is not None:
            promoted_media = []
            for item in candidate["media"]:
                destination_path = (
                    f"listings/{normalized.identity.listing_id}/{item['sha256']}"
                )
                stored = self.storage.copy(
                    source_bucket=item["bucket"],
                    source_path=item["object_path"],
                    destination_bucket=self.media_bucket,
                    destination_path=destination_path,
                    sha256=item["sha256"],
                    byte_size=item["byte_size"],
                    content_type=item["mime_type"],
                )
                promoted_media.append(
                    {**item, "bucket": stored.bucket, "object_path": stored.path}
                )
        media = promote_listing_media(
            self.repository.session,
            normalized.identity.listing_id,
            promoted_media,
        )
        result = {
            "listing_id": str(normalized.identity.listing_id),
            "observation_id": str(normalized.observation_id),
            "media": media,
        }
        self.repository.mark_media_promoted(candidate["revision_id"])
        # Compatibility with lightweight repository fakes used by existing
        # promotion contract tests; production repositories always implement it.
        mark_draft = getattr(self.repository, "mark_listing_draft", None)
        if mark_draft is not None and candidate["core_listing_id"] is None:
            mark_draft(str(normalized.identity.listing_id))
        self.repository.record_promotion(
            candidate=candidate,
            reviewer=reviewer,
            decision="approved",
            promotion_result=result,
        )
        return {
            "item_id": item_id,
            "status": "approved",
            "promotion_listing_id": result["listing_id"],
        }

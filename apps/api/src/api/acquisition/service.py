import hashlib
import re
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import urlparse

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
    from api.domain.listing_scope import source_scope
    declared = source_scope(payload).value
    if declared in {"room", "whole_unit"}:
        return declared
    text = " ".join(
        str(payload.get(field) or "") for field in ("room_type", "title", "description")
    )
    if ROOM_PATTERN.search(text) and not WHOLE_UNIT_PATTERN.search(text):
        return "room"
    return "whole_unit"


def visual_furnishing_evidence(
    detections: dict[str, float],
) -> dict[str, object] | None:
    strong = {"bed", "couch", "dining_table"} & detections.keys()
    supportive = {
        "chair",
        "tv",
        "microwave",
        "oven",
        "sink",
        "refrigerator",
    } & detections.keys()
    if not strong and len(supportive) < 2:
        return None
    labels = sorted(strong | supportive)
    confidence = max(detections[label] for label in labels)
    return {
        "source": "photo_inference",
        "provider": "local_yolox",
        "model": "yolox_tiny_coco",
        "inference_kind": "furnishing_support",
        "confidence": round(confidence, 4),
        "value": "furnished",
        "detected_objects": labels,
    }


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
        processed_external_ids = set(checkpoint.get("processed_external_ids", []))
        external_publication_outcomes = dict(checkpoint.get("external_publication_outcomes", {}))
        page_url = checkpoint.get("next_page_url") or job.snapshot.start_url
        page_count = int(checkpoint.get("page_count", 0))
        pass_number = int(checkpoint.get("stability_pass", 1))
        pass_page_count = int(checkpoint.get("pass_page_count", 0))
        pass_new_eligible = int(checkpoint.get("pass_new_eligible", 0))
        stable_passes = int(checkpoint.get("stable_passes", 0))
        item_count = int(checkpoint.get("item_count", 0))
        filtered_out_count = int(checkpoint.get("filtered_out_count", 0))
        missing_published_at_count = int(
            checkpoint.get("missing_published_at_count", 0)
        )
        duplicate_suppressed_count = int(
            checkpoint.get("duplicate_suppressed_count", 0)
        )
        media_kept_count = int(checkpoint.get("media_kept_count", 0))
        media_filtered_count = int(checkpoint.get("media_filtered_count", 0))
        media_filter_reasons = Counter(checkpoint.get("media_filter_reasons") or {})
        visited_pages = set(checkpoint.get("visited_pages", []))
        current_pass_pages = set(checkpoint.get("current_pass_pages", []))
        publication_outcomes = dict(checkpoint.get("publication_outcomes", {}))
        older_page_streak = int(checkpoint.get("older_page_streak", 0))
        pending_catalogs = list(checkpoint.get("pending_catalogs", []))
        catalog_routes = dict(checkpoint.get("catalog_routes", {}))
        catalog_page_evidence = dict(checkpoint.get("catalog_page_evidence", {}))
        source_catalog_scope = bool(checkpoint.get("source_catalog_scope", False))
        page_memberships = dict(checkpoint.get("page_memberships", {}))
        in_progress_page = checkpoint.get("in_progress_page")
        coverage_complete = False
        coverage_termination = "bounded_or_partial"
        required_stable_passes = (
            job.parameters.stability_passes
            if job.parameters.mode == JobMode.INCREMENTAL
            and job.parameters.item_limit is None
            and job.parameters.page_limit is None
            else 1
        )
        max_passes = required_stable_passes + 2
        if checkpoint.get("next_page_url") is None and current_pass_pages:
            if stable_passes >= required_stable_passes:
                page_url = None
                coverage_complete = True
                coverage_termination = "publication_window_converged"
            else:
                pass_number += 1
                pass_page_count = 0
                pass_new_eligible = 0
                older_page_streak = 0
                current_pass_pages = set()
                page_memberships = {}
                pending_catalogs = []
                page_url = job.snapshot.start_url

        def save_progress(next_page_url: str | None) -> None:
            progress = {
                "processed_urls": sorted(processed),
                "processed_external_ids": sorted(processed_external_ids),
                "external_publication_outcomes": external_publication_outcomes,
                "visited_pages": sorted(visited_pages),
                "current_pass_pages": sorted(current_pass_pages),
                "publication_outcomes": publication_outcomes,
                "page_count": page_count,
                "pass_page_count": pass_page_count,
                "stability_pass": pass_number,
                "pass_new_eligible": pass_new_eligible,
                "stable_passes": stable_passes,
                "older_page_streak": older_page_streak,
                "item_count": item_count,
                "filtered_out_count": filtered_out_count,
                "missing_published_at_count": missing_published_at_count,
                "duplicate_suppressed_count": duplicate_suppressed_count,
                "media_kept_count": media_kept_count,
                "media_filtered_count": media_filtered_count,
                "media_filter_reasons": dict(media_filter_reasons),
                "next_page_url": next_page_url,
                "pending_catalogs": pending_catalogs,
                "catalog_routes": catalog_routes,
                "catalog_page_evidence": catalog_page_evidence,
                "source_catalog_scope": source_catalog_scope,
                "page_memberships": page_memberships,
                "in_progress_page": in_progress_page,
            }
            if not self.repository.heartbeat(
                job.id, job.lease_owner, self.lease_seconds, progress
            ):
                self.repository.rollback()
                raise AcquisitionError("WORKER.LEASE_EXPIRED", "job lease expired")

        while page_url:
            if (
                job.parameters.page_limit is not None
                and pass_page_count >= job.parameters.page_limit
                and in_progress_page != page_url
                # Older checkpoints saved the current URL before finishing it.
                and not (
                    in_progress_page is None
                    and pass_page_count > len(current_pass_pages)
                )
            ) or (
                job.parameters.item_limit is not None
                and item_count >= job.parameters.item_limit
            ):
                break
            if page_url in current_pass_pages:
                raise AcquisitionError(
                    "SOURCE.PAGINATION_UNSTABLE",
                    f"pagination revisited {page_url} within one pass",
                    retryable=True,
                )

            discovery = None
            for attempt in range(3):
                page = self.executor.fetch(self.adapter.validate_url(page_url))
                if (
                    getattr(self.adapter, "key", None) == "shichengzufang"
                    and page.content_type not in {"text/html", "application/xhtml+xml"}
                ):
                    raise AcquisitionError("ADAPTER.CATALOG_INVALID", "catalog response is not HTML")
                candidate = self.adapter.discover(page.text, page_url)
                if not candidate.pagination_anomaly:
                    discovery = candidate
                    break
                self.repository.add_event(
                    job.id,
                    "page.pagination_retry",
                    {"page_url": page_url, "attempt": attempt + 1},
                )
                self.repository.commit()
                self.sleep(max(1, job.parameters.request_interval_ms / 1000))
            if discovery is None:
                raise AcquisitionError(
                    "SOURCE.PAGINATION_UNSTABLE",
                    f"source returned a regressive next link for {page_url}",
                    retryable=True,
                )

            catalog_page_evidence[f"{pass_number}:{page_url}"] = {
                "sha256": hashlib.sha256(page.content).hexdigest(),
                "listing_count": len(discovery.listing_urls),
                "next_page_url": discovery.next_page_url,
                "catalog_urls": list(discovery.catalog_urls),
            }

            resuming_page = in_progress_page == page_url or (
                in_progress_page is None
                and pass_page_count > len(current_pass_pages)
            )
            if not resuming_page:
                page_count += 1
                pass_page_count += 1
            in_progress_page = page_url
            if discovery.listing_urls:
                identity = getattr(self.adapter, "_catalog_identity", lambda url: urlparse(url).path)(page_url)
                digest = hashlib.sha256("\n".join(sorted(discovery.listing_urls)).encode()).hexdigest()
                membership = f"{identity!r}:{digest}"
                previous_page = page_memberships.get(membership)
                if previous_page is not None and previous_page != page_url:
                    raise AcquisitionError(
                        "SOURCE.PAGINATION_UNSTABLE", "different catalog pages repeated identical membership", retryable=True
                    )
                page_memberships[membership] = page_url
            if discovery.catalog_label is not None:
                catalog_identity = getattr(self.adapter, "_catalog_identity", lambda url: urlparse(url).path)
                for route in catalog_routes.values():
                    for label, target in route.items():
                        if catalog_identity(target) == catalog_identity(page_url) and label != discovery.catalog_label:
                            raise AcquisitionError(
                                "ADAPTER.CATALOG_INVALID", "category label differs from admitted source catalog link"
                            )
            if discovery.catalog_urls:
                source_catalog_scope = source_catalog_scope or discovery.source_catalog_scope
                catalog_routes[f"{pass_number}:{page_url}"] = discovery.catalog_evidence
                for catalog_url in discovery.catalog_urls:
                    if catalog_url in current_pass_pages:
                        raise AcquisitionError(
                            "SOURCE.PAGINATION_UNSTABLE", "catalog routing revisited a completed page", retryable=True
                        )
                pending_catalogs = list(dict.fromkeys((*discovery.catalog_urls, *pending_catalogs)))
            page_outcomes: list[str] = []
            for detail_url in discovery.listing_urls:
                if detail_url in processed:
                    if outcome := publication_outcomes.get(detail_url):
                        page_outcomes.append(outcome)
                    continue
                if (
                    job.parameters.item_limit is not None
                    and item_count >= job.parameters.item_limit
                ):
                    break
                self.sleep(job.parameters.request_interval_ms / 1000)
                response = self.executor.fetch(self.adapter.validate_url(detail_url))
                detail = self.adapter.extract(response.text, detail_url)
                if detail.external_id in processed_external_ids:
                    processed.add(detail_url)
                    outcome = external_publication_outcomes.get(detail.external_id, "unknown")
                    publication_outcomes[detail_url] = outcome
                    page_outcomes.append(outcome)
                    save_progress(page_url)
                    self.repository.commit()
                    continue
                if detail.source_published_at is None:
                    missing_published_at_count += 1
                    outcome = "unknown"
                    if (
                        job.parameters.mode == JobMode.INCREMENTAL
                        and job.parameters.strict_publication_window
                        and (
                            job.parameters.published_from is not None
                            or job.parameters.published_to is not None
                        )
                    ):
                        processed.add(detail_url)
                        processed_external_ids.add(detail.external_id)
                        external_publication_outcomes[detail.external_id] = outcome
                        publication_outcomes[detail_url] = outcome
                        page_outcomes.append(outcome)
                        filtered_out_count += 1
                        self.repository.add_event(
                            job.id,
                            "item.publication_time_unknown",
                            {
                                "external_id": detail.external_id,
                                "source_url": detail_url,
                            },
                        )
                        save_progress(page_url)
                        self.repository.commit()
                        continue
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
                    outcome = (
                        "before"
                        if job.parameters.published_from is not None
                        and detail.source_published_at < job.parameters.published_from
                        else "after"
                    )
                    processed.add(detail_url)
                    processed_external_ids.add(detail.external_id)
                    external_publication_outcomes[detail.external_id] = outcome
                    publication_outcomes[detail_url] = outcome
                    page_outcomes.append(outcome)
                    filtered_out_count += 1
                    self.repository.add_event(
                        job.id,
                        "item.outside_publication_window",
                        {
                            "external_id": detail.external_id,
                            "source_url": detail_url,
                            "source_published_at": detail.source_published_at.isoformat(),
                        },
                    )
                    save_progress(page_url)
                    self.repository.commit()
                    continue
                else:
                    outcome = "in"
                publication_outcomes[detail_url] = outcome
                page_outcomes.append(outcome)
                raw_hash = hashlib.sha256(response.content).hexdigest()
                save_progress(page_url)
                self.repository.commit()
                known_object = getattr(
                    self.repository, "known_stored_object", lambda *_args: None
                )
                raw = known_object(raw_hash, "text/html") or self.storage.put(
                    bucket=self.bucket,
                    path=f"raw/{raw_hash}.html",
                    content=response.content,
                    content_type="text/html",
                )
                previous_payload = self.repository.latest_payload(
                    job.source_id, detail.external_id
                )
                previous_evidence = (
                    ((previous_payload or {}).get("source_details") or {}).get(
                        "fact_evidence", {}
                    )
                    if isinstance((previous_payload or {}).get("source_details"), dict)
                    else {}
                )
                if (
                    detail.furnishing is None
                    and (previous_payload or {}).get("furnishing") == "furnished"
                    and isinstance(previous_evidence.get("furnishing"), dict)
                    and (
                        previous_evidence["furnishing"].get("source")
                        == "photo_inference"
                        or str(
                            previous_evidence["furnishing"].get("source", "")
                        ).startswith("listing_photos:")
                    )
                ):
                    evidence = dict(detail.source_details.fact_evidence)
                    evidence["furnishing"] = previous_evidence["furnishing"]
                    detail = detail.model_copy(
                        update={
                            "furnishing": "furnished",
                            "source_details": detail.source_details.model_copy(
                                update={
                                    "furnishing": "furnished",
                                    "fact_evidence": evidence,
                                }
                            ),
                        }
                    )
                payload = detail.model_dump(mode="json", exclude={"contact", "images"})
                diff = material_diff(previous_payload, payload)
                latest_media = getattr(
                    self.repository, "latest_media_objects", lambda *_args: None
                )(job.source_id, detail.external_id)
                preflight_urls = {
                    image.url
                    for image in detail.images
                    if self.image_filter.preflight(image.url).accepted
                }
                if (
                    not diff
                    and latest_media is not None
                    and preflight_urls == set(latest_media)
                    and self.repository.contact_snapshot_matches(
                        job.source_id,
                        detail.external_id,
                        self.adapter.parser_version,
                        detail.contact,
                    )
                ):
                    item_id = self.repository.touch_unchanged_item(
                        job_id=job.id,
                        source_id=job.source_id,
                        external_id=detail.external_id,
                        source_url=detail_url,
                        observed_at=datetime.now(UTC),
                    )
                    if item_id is None:
                        raise AcquisitionError(
                            "DATABASE.ITEM_MISSING",
                            f"unchanged item disappeared: {detail.external_id}",
                            retryable=True,
                        )
                    find_duplicate = getattr(
                        self.repository, "find_staged_duplicate", None
                    )
                    duplicate = (
                        find_duplicate(
                            source_id=job.source_id,
                            item_id=item_id,
                            external_id=detail.external_id,
                            payload=payload,
                            image_hashes={
                                stored.sha256 for stored in latest_media.values()
                            },
                        )
                        if callable(find_duplicate)
                        else None
                    )
                    if (
                        duplicate is not None
                        and self.repository.suppress_staged_duplicate(
                            job_id=job.id,
                            item_id=item_id,
                            revision_id=self.repository.latest_revision_id(item_id),
                            external_id=detail.external_id,
                            duplicate=duplicate,
                        )
                    ):
                        duplicate_suppressed_count += 1
                    processed.add(detail_url)
                    processed_external_ids.add(detail.external_id)
                    external_publication_outcomes[detail.external_id] = outcome
                    item_count += 1
                    pass_new_eligible += 1
                    save_progress(page_url)
                    self.repository.add_event(
                        job.id,
                        "item.unchanged",
                        {"external_id": detail.external_id, "source_url": detail_url},
                    )
                    self.repository.commit()
                    continue
                stored_media = []
                filtered_media: list[dict[str, object]] = []
                stored_hashes: set[str] = set()
                furnishing_detections: dict[str, float] = {}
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
                    for label, score in assessment.furnishing_objects:
                        furnishing_detections[label] = max(
                            furnishing_detections.get(label, 0.0), score
                        )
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
                    save_progress(page_url)
                    self.repository.commit()
                    stored = known_object(digest, fetched.content_type) or self.storage.put(
                        bucket=self.bucket,
                        path=f"media/{digest}.{extension}",
                        content=fetched.content,
                        content_type=fetched.content_type,
                    )
                    stored_media.append((image.url, image.position, stored))
                    media_kept_count += 1
                if detail.furnishing is None and (
                    furnishing_evidence := visual_furnishing_evidence(
                        furnishing_detections
                    )
                ):
                    evidence = dict(detail.source_details.fact_evidence)
                    evidence["furnishing"] = furnishing_evidence
                    detail = detail.model_copy(
                        update={
                            "furnishing": "furnished",
                            "source_details": detail.source_details.model_copy(
                                update={
                                    "furnishing": "furnished",
                                    "fact_evidence": evidence,
                                }
                            ),
                            "evidence": {
                                **detail.evidence,
                                "furnishing": "furnished (photo evidence)",
                            },
                        }
                    )
                    payload = detail.model_dump(
                        mode="json", exclude={"contact", "images"}
                    )
                    diff = material_diff(previous_payload, payload)
                    self.repository.add_event(
                        job.id,
                        "listing.fact_inferred",
                        {
                            "external_id": detail.external_id,
                            "field": "furnishing",
                            "evidence": furnishing_evidence,
                        },
                    )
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
                item_id, created = self.repository.accept_revision(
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
                find_duplicate = getattr(
                    self.repository, "find_staged_duplicate", None
                )
                duplicate = (
                    find_duplicate(
                        source_id=job.source_id,
                        item_id=item_id,
                        external_id=detail.external_id,
                        payload=payload,
                        image_hashes={stored.sha256 for _, _, stored in stored_media},
                    )
                    if callable(find_duplicate)
                    else None
                )
                if (
                    duplicate is not None
                    and self.repository.suppress_staged_duplicate(
                        job_id=job.id,
                        item_id=item_id,
                        revision_id=self.repository.latest_revision_id(item_id),
                        external_id=detail.external_id,
                        duplicate=duplicate,
                    )
                ):
                    duplicate_suppressed_count += 1
                processed.add(detail_url)
                processed_external_ids.add(detail.external_id)
                external_publication_outcomes[detail.external_id] = outcome
                item_count += 1
                pass_new_eligible += 1
                save_progress(page_url)
                self.repository.add_event(
                    job.id,
                    "item.accepted" if created else "item.unchanged",
                    {"external_id": detail.external_id, "source_url": detail_url},
                )
                self.repository.commit()
            page_was_truncated = (
                job.parameters.item_limit is not None
                and item_count >= job.parameters.item_limit
                and any(url not in processed for url in discovery.listing_urls)
            )
            current_pass_pages.add(page_url)
            visited_pages.add(page_url)
            in_progress_page = None
            page_url = discovery.next_page_url or (pending_catalogs.pop(0) if pending_catalogs else None)
            # Source catalogs contain bumped/pinned and unknown-date items. Old
            # dates do not prove that later pages are outside the frozen window.
            older_page_streak = 0
            checkpoint["next_page_url"] = page_url
            save_progress(page_url)
            self.repository.commit()
            if page_url:
                self.sleep(job.parameters.request_interval_ms / 1000)

            if page_url is None and page_was_truncated:
                coverage_termination = "bounded_or_partial"
                break
            if page_url is None:
                if required_stable_passes == 1:
                    coverage_complete = True
                    coverage_termination = "source_exhausted"
                    break
                stable_passes = stable_passes + 1 if pass_new_eligible == 0 else 1
                save_progress(None)
                self.repository.add_event(
                    job.id,
                    "pass.completed",
                    {
                        "pass": pass_number,
                        "new_eligible": pass_new_eligible,
                        "stable_passes": stable_passes,
                        "frontier": coverage_termination,
                    },
                )
                self.repository.commit()
                if stable_passes >= required_stable_passes:
                    coverage_complete = True
                    coverage_termination = "publication_window_converged"
                    break
                if pass_number >= max_passes:
                    raise AcquisitionError(
                        "SOURCE.WINDOW_NOT_STABLE",
                        "publication window did not converge across repeated passes",
                        retryable=True,
                    )
                pass_number += 1
                pass_page_count = 0
                pass_new_eligible = 0
                older_page_streak = 0
                current_pass_pages = set()
                page_memberships = {}
                pending_catalogs = []
                page_url = job.snapshot.start_url

        observed_item_count = item_count
        cached_in_window_count = 0
        duplicate_excluded_count = duplicate_suppressed_count
        reconcile_window = getattr(
            self.repository, "reconcile_incremental_window", None
        )
        if (
            job.parameters.mode == JobMode.INCREMENTAL
            and coverage_complete
            and job.parameters.published_from is not None
            and job.parameters.published_to is not None
            and callable(reconcile_window)
        ):
            inventory = reconcile_window(
                job_id=job.id,
                source_id=job.source_id,
                published_from=job.parameters.published_from,
                published_to=job.parameters.published_to,
            )
            item_count = inventory["retained_count"]
            cached_in_window_count = inventory["cached_count"]
            duplicate_excluded_count = inventory["duplicate_count"]
        checkpoint.update(
            {
                "processed_urls": sorted(processed),
                "processed_external_ids": sorted(processed_external_ids),
                "external_publication_outcomes": external_publication_outcomes,
                "visited_pages": sorted(visited_pages),
                "current_pass_pages": sorted(current_pass_pages),
                "publication_outcomes": publication_outcomes,
                "page_count": page_count,
                "pass_page_count": pass_page_count,
                "stability_pass": pass_number,
                "pass_new_eligible": pass_new_eligible,
                "stable_passes": stable_passes,
                "older_page_streak": older_page_streak,
                "item_count": item_count,
                "observed_item_count": observed_item_count,
                "cached_in_window_count": cached_in_window_count,
                "filtered_out_count": filtered_out_count,
                "missing_published_at_count": missing_published_at_count,
                "duplicate_suppressed_count": duplicate_suppressed_count,
                "duplicate_excluded_count": duplicate_excluded_count,
                "media_kept_count": media_kept_count,
                "media_filtered_count": media_filtered_count,
                "media_filter_reasons": dict(media_filter_reasons),
                "next_page_url": page_url,
                "coverage_complete": coverage_complete,
                "source_coverage_complete": coverage_complete and (
                    source_catalog_scope or getattr(self.adapter, "key", None) != "shichengzufang"
                ),
                "source_catalog_scope": source_catalog_scope,
                "coverage_termination": coverage_termination,
                "pending_catalogs": pending_catalogs,
                "catalog_routes": catalog_routes,
                "catalog_page_evidence": catalog_page_evidence,
                "page_memberships": page_memberships,
                "in_progress_page": in_progress_page,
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
        "ADAPTER.CATALOG_INVALID",
        "ADAPTER.CATALOG_SCOPE_UNSUPPORTED",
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
                availability_text=payload.get("availability_text"),
                max_occupants=payload.get("max_occupants"),
                property_type=payload.get("property_type"),
                furnished_status=payload.get("furnishing"),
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

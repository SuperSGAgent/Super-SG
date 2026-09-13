"""Read-only impact audit for the Shichengzufang v5 evidence boundary.

Run with the same database and storage environment as the acquisition worker.
The command reads the latest immutable raw revision, reparses it, and emits only
field-level differences and counts. It never writes to PostgreSQL or Storage.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from typing import Any

import httpx
from sqlalchemy import create_engine, text

from api.acquisition.adapters.shichengzufang import ShichengzufangAdapter
from api.acquisition.domain import AcquisitionError
from api.acquisition.evidence_audit import evidence_diff
from api.acquisition.storage import SupabaseObjectStorage
from api.config import settings


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--external-id")
    parser.add_argument("--summary-only", action="store_true")
    return parser.parse_args()


def _rows(limit: int, external_id: str | None) -> list[dict[str, Any]]:
    if limit < 1 or limit > 5000:
        raise SystemExit("--limit must be between 1 and 5000")
    engine = create_engine(settings.DATABASE_URL)
    statement = text("""
        SELECT item.external_id,item.source_url,item.core_listing_id::text,
               item.review_status,revision.parsed_payload,
               revision.raw_bucket,revision.raw_path,revision.raw_sha256,
               revision.parser_version
        FROM acquisition_items item
        JOIN acquisition_sources source ON source.id=item.source_id
        JOIN acquisition_revisions revision ON revision.id=item.latest_revision_id
        WHERE source.adapter_key='shichengzufang'
          AND (CAST(:external_id AS text) IS NULL OR item.external_id=:external_id)
        ORDER BY item.external_id
        LIMIT :limit
    """)
    with engine.connect() as connection:
        return [
            dict(row)
            for row in connection.execute(
                statement, {"external_id": external_id, "limit": limit}
            ).mappings()
        ]


def main() -> None:
    args = _arguments()
    if not settings.ACQUISITION_STORAGE_URL or not settings.ACQUISITION_STORAGE_SERVICE_KEY:
        raise SystemExit("acquisition storage environment is required")
    storage = SupabaseObjectStorage(
        settings.ACQUISITION_STORAGE_URL,
        settings.ACQUISITION_STORAGE_SERVICE_KEY,
    )
    adapter = ShichengzufangAdapter()
    affected: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    field_counts: Counter[str] = Counter()
    removed_tags: Counter[str] = Counter()
    rows = _rows(args.limit, args.external_id)
    for row in rows:
        try:
            signed_url = storage.create_signed_url(
                bucket=row["raw_bucket"], path=row["raw_path"]
            )
            response = httpx.get(signed_url, timeout=20)
            response.raise_for_status()
            if hashlib.sha256(response.content).hexdigest() != row["raw_sha256"]:
                raise ValueError("raw evidence hash mismatch")
            detail = adapter.extract(response.text, row["source_url"])
            reparsed = detail.model_dump(mode="json", exclude={"contact", "images"})
            changes = evidence_diff(row["parsed_payload"], reparsed)
            if changes:
                field_counts.update(changes.keys())
                source_details = changes.get("source_details")
                if source_details:
                    before = set((source_details["before"] or {}).get("tags") or [])
                    after = set((source_details["after"] or {}).get("tags") or [])
                    removed_tags.update(before - after)
                affected.append(
                    {
                        "external_id": row["external_id"],
                        "previous_parser": row["parser_version"],
                        "new_parser": adapter.parser_version,
                        "changed_fields": sorted(changes),
                        "changes": changes,
                        "core_listing_id": row["core_listing_id"],
                        "requires_review": row["core_listing_id"] is not None,
                    }
                )
        except (AcquisitionError, httpx.HTTPError, ValueError, RuntimeError) as exc:
            failures.append(
                {"external_id": row["external_id"], "error": type(exc).__name__}
            )
    business_fields = {
        "availability_text",
        "max_occupants",
        "property_type",
        "furnishing",
    }
    business_affected = [
        item
        for item in affected
        if business_fields.intersection(item["changed_fields"])
    ]
    output = {
        "mode": "read_only",
        "parser_version": adapter.parser_version,
        "scanned": len(rows),
        "affected": len(affected),
        "business_field_affected": len(business_affected),
        "approved_core_requiring_review": sum(
            1 for item in business_affected if item["requires_review"]
        ),
        "changed_field_counts": dict(sorted(field_counts.items())),
        "top_removed_tags": removed_tags.most_common(20),
        "failures": failures,
        "items": [] if args.summary_only else affected,
    }
    print(
        json.dumps(
            output,
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    )


if __name__ == "__main__":
    main()

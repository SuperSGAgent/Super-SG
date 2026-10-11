"""Dry-run-first, immutable-manifest relocation of registered legacy media."""

import hashlib
import json
import os
from pathlib import Path
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from api.config import settings
from api.domain.media import MediaError, StoredObject
from api.persistence.models import ListingMedia

IDENTITY_FIELDS = (
    "id",
    "listing_id",
    "upload_session_id",
    "uploader_user_id",
    "sha256",
    "byte_size",
    "position",
    "media_type",
    "content_type",
    "storage_backend",
    "storage_bucket",
    "storage_path",
)


def identity(asset) -> dict:
    return {
        key: str(value) if isinstance(value := getattr(asset, key), UUID) else value
        for key in IDENTITY_FIELDS
    }


def digest_manifest(value: dict) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
    ).hexdigest()


def database_identity(engine) -> str:
    url = engine.url
    return digest_manifest(
        {
            "driver": url.drivername,
            "host": url.host,
            "port": url.port,
            "database": url.database,
        }
    )


def local_bytes(root: Path, path: str, *, size: int, sha256: str) -> bytes:
    # Walk using directory file descriptors; a swapped parent symlink cannot escape the root.
    parts = path.split("/")
    if (
        root.is_symlink()
        or not parts
        or any(part in {"", ".", ".."} for part in parts)
        or "\\" in path
        or "\x00" in path
        or not 0 < size <= settings.MEDIA_MAX_BYTES
    ):
        raise MediaError("MEDIA.MIGRATION_INVALID_PATH", 422)
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts[:-1]:
            child = os.open(
                part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory
            )
            os.close(directory)
            directory = child
        descriptor = os.open(
            parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
        )
        with os.fdopen(descriptor, "rb") as source:
            import stat

            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise MediaError("MEDIA.MIGRATION_INVALID_FILE", 422)
            content = source.read(size + 1)
    finally:
        os.close(directory)
    if len(content) != size or hashlib.sha256(content).hexdigest() != sha256:
        raise MediaError("MEDIA.MIGRATION_CONTENT_MISMATCH", 422)
    return content


def plan_migration(
    session: Session, *, root: Path, ids: list[UUID], target_url: str, bucket: str
) -> dict:
    if not 1 <= len(ids) <= 100 or len(ids) != len(set(ids)):
        raise MediaError("MEDIA.MIGRATION_INVALID_BATCH", 422)
    rows = {
        item.id: item
        for item in session.scalars(
            select(ListingMedia).where(ListingMedia.id.in_(ids))
        )
    }
    entries = []
    for media_id in ids:
        asset = rows.get(media_id)
        entry = {"id": str(media_id), "status": "unavailable"}
        if asset is not None:
            entry["before"] = identity(asset)
            if asset.storage_backend != "local_dev":
                entry["status"] = "not_local"
            else:
                try:
                    local_bytes(
                        root,
                        asset.storage_path,
                        size=asset.byte_size,
                        sha256=asset.sha256,
                    )
                    entry.update(
                        status="ready", destination=f"legacy/{asset.id}/{asset.sha256}"
                    )
                except (OSError, MediaError):
                    entry["status"] = "invalid_source"
        entries.append(entry)
    payload = {
        "version": 1,
        "database": database_identity(session.get_bind()),
        "schema": session.scalar(text("SELECT current_schema()")),
        "storage_url": target_url.rstrip("/"),
        "bucket": bucket,
        "entries": entries,
    }
    return {"digest": digest_manifest(payload), "payload": payload}


def apply_migration(
    engine,
    *,
    root: Path,
    manifest: dict,
    approved_digest: str,
    target_url: str,
    bucket: str,
    storage,
) -> list[dict]:
    payload = manifest.get("payload", {})
    if (
        manifest.get("digest") != approved_digest
        or digest_manifest(payload) != approved_digest
        or payload.get("database") != database_identity(engine)
        or payload.get("storage_url") != target_url.rstrip("/")
        or payload.get("bucket") != bucket
        or payload.get("version") != 1
    ):
        raise MediaError("MEDIA.MIGRATION_MANIFEST_MISMATCH", 409)
    entries = payload.get("entries", [])
    if not 1 <= len(entries) <= 100 or len({entry["id"] for entry in entries}) != len(
        entries
    ):
        raise MediaError("MEDIA.MIGRATION_INVALID_BATCH", 422)
    results = []
    for entry in entries:
        if entry["status"] != "ready":
            results.append({"id": entry["id"], "status": "skipped"})
            continue
        before = entry["before"]
        destination = f"legacy/{entry['id']}/{before['sha256']}"
        if (
            entry["destination"] != destination
            or before["id"] != entry["id"]
            or before["storage_backend"] != "local_dev"
        ):
            raise MediaError("MEDIA.MIGRATION_MANIFEST_MISMATCH", 409)
        expected = before | {
            "storage_backend": "supabase",
            "storage_bucket": bucket,
            "storage_path": destination,
        }
        with Session(engine) as session, session.begin():
            if session.scalar(text("SELECT current_schema()")) != payload.get("schema"):
                raise MediaError("MEDIA.MIGRATION_MANIFEST_MISMATCH", 409)
            asset = session.scalar(
                select(ListingMedia)
                .where(ListingMedia.id == UUID(entry["id"]))
                .with_for_update()
            )
            if asset is None or identity(asset) not in (before, expected):
                results.append({"id": entry["id"], "status": "conflict"})
                continue
            stored = StoredObject(
                bucket,
                destination,
                before["sha256"],
                before["byte_size"],
                before["content_type"],
            )
            if identity(asset) == expected:
                storage.verify(stored)
                results.append({"id": entry["id"], "status": "already_migrated"})
                continue
            content = local_bytes(
                root,
                before["storage_path"],
                size=before["byte_size"],
                sha256=before["sha256"],
            )
            storage.put(
                bucket=bucket,
                path=destination,
                content=content,
                content_type=before["content_type"],
            )
            storage.verify(stored)
            asset.storage_backend, asset.storage_bucket, asset.storage_path = (
                "supabase",
                bucket,
                destination,
            )
        results.append({"id": entry["id"], "status": "migrated"})
    return results


def inventory_owner_orphans(
    session: Session, *, storage, bucket: str, limit: int = 100
) -> dict:
    if not 1 <= limit <= 1000:
        raise MediaError("MEDIA.INVALID_LIMIT", 422)
    pending, candidates, requests = ["owner", "legacy"], [], 0
    while pending and requests < limit and len(candidates) < limit:
        prefix = pending.pop(0)
        rows = storage.list_objects(
            bucket=bucket, prefix=prefix, limit=min(100, limit - len(candidates))
        )
        requests += 1
        for row in rows:
            path = prefix + "/" + row["name"]
            if row.get("id") is None:
                pending.append(path)
            elif (
                session.scalar(
                    select(ListingMedia.id).where(
                        ListingMedia.storage_bucket == bucket,
                        ListingMedia.storage_path == path,
                    )
                )
                is None
            ):
                candidates.append(path)
    return {
        "candidates": candidates,
        "partial": True,
        "requests": requests,
        "note": "Bounded candidates only; concurrent/uncommitted writes may be included. No deletion is performed.",
    }

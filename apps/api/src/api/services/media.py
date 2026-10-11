"""Authority for private media uploads, references and short-lived reads."""

import hashlib
from datetime import UTC, datetime, timedelta
from urllib.parse import unquote
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from api.config import settings
from api.domain.media import (
    OWNER_MEDIA_TYPES,
    MediaError,
    MediaReadGrant,
    MediaReadRequest,
    MediaReadResult,
)
from api.persistence.media import MediaRepository
from api.persistence.models import ListingMedia
from api.security.auth import AuthenticatedPrincipal, permissions_for
from api.storage import StorageError, SupabaseObjectStorage


def storage_client() -> SupabaseObjectStorage:
    return SupabaseObjectStorage(
        settings.ACQUISITION_STORAGE_URL, settings.ACQUISITION_STORAGE_SERVICE_KEY
    )


def validate_upload(content_type: str, filename: str) -> tuple[str, str]:
    media_type = OWNER_MEDIA_TYPES.get(content_type)
    if not media_type:
        raise MediaError("MEDIA.UNSUPPORTED_TYPE", 415)
    name = unquote(filename)
    if (
        not name
        or len(name) > 255
        or name in {".", ".."}
        or any(c in name for c in "/\\")
        or any(ord(c) < 32 for c in name)
    ):
        raise MediaError("MEDIA.INVALID_FILENAME", 422)
    return media_type, name


def store_upload(
    session: Session,
    *,
    owner: str,
    upload_session_id: UUID,
    content: bytes,
    content_type: str,
    filename: str,
    analysis: str | None,
    storage=None,
) -> ListingMedia:
    media_type, name = validate_upload(content_type, filename)
    if not content or len(content) > settings.MEDIA_MAX_BYTES:
        raise MediaError("MEDIA.INVALID_SIZE", 413)
    media_id = uuid4()
    storage = storage or storage_client()
    path = f"owner/{upload_session_id}/{media_id}"
    try:
        stored = storage.put(
            bucket=settings.LISTING_MEDIA_BUCKET,
            path=path,
            content=content,
            content_type=content_type,
        )
    except StorageError as exc:
        raise MediaError("MEDIA.STORAGE_UNAVAILABLE") from exc
    asset = ListingMedia(
        id=media_id,
        upload_session_id=upload_session_id,
        uploader_user_id=owner,
        media_type=media_type,
        content_type=content_type,
        original_filename=name,
        storage_backend="supabase",
        storage_bucket=stored.bucket,
        storage_path=stored.path,
        sha256=hashlib.sha256(content).hexdigest(),
        byte_size=len(content),
        analysis=analysis,
    )
    MediaRepository(session).add(asset)
    return asset


def read_media_urls(
    session: Session,
    principal: AuthenticatedPrincipal,
    request: MediaReadRequest,
    *,
    storage=None,
) -> MediaReadResult:
    permissions = permissions_for(principal)
    review = settings.LISTING_REVIEW_PERMISSION in permissions
    intake = settings.LISTING_INTAKE_PERMISSION in permissions
    search = settings.LISTING_SEARCH_PERMISSION in permissions
    repository = MediaRepository(session)
    core = repository.core(
        [item.id for item in request.references if item.kind == "core"]
    )
    staged = (
        repository.staged(
            [item.id for item in request.references if item.kind == "staged"]
        )
        if review
        else {}
    )
    storage = storage or storage_client()
    ttl = settings.MEDIA_READ_URL_TTL_SECONDS
    if not 1 <= ttl <= 300:
        raise MediaError("MEDIA.CONFIGURATION_UNAVAILABLE")
    grants = []
    for ref in request.references:
        grant = MediaReadGrant(**ref.model_dump())
        bucket = path = None
        if ref.kind == "core" and ref.id in core:
            asset, listing = core[ref.id]
            allowed = (intake and asset.uploader_user_id == principal.subject) or (
                listing is not None
                and (
                    review
                    or (
                        search
                        and listing.publication_status == "published"
                        and listing.status == "active"
                    )
                )
            )
            if (
                allowed
                and asset.storage_backend in {None, "supabase"}
                and asset.storage_bucket == settings.LISTING_MEDIA_BUCKET
                and asset.content_type.startswith(("image/", "video/"))
            ):
                bucket, path = asset.storage_bucket, asset.storage_path
        elif ref.kind == "staged" and ref.id in staged:
            asset = staged[ref.id]
            if asset["bucket"] == settings.ACQUISITION_STAGING_BUCKET and asset[
                "mime_type"
            ].startswith("image/"):
                bucket, path = asset["bucket"], asset["object_path"]
        if bucket and path:
            try:
                # Expiry is conservative: measured before the upstream call.
                expires = datetime.now(UTC) + timedelta(seconds=ttl)
                url = storage.create_signed_url(
                    bucket=bucket, path=path, expires_in=ttl
                )
                grant = grant.model_copy(
                    update={
                        "url": url,
                        "expires_at": expires,
                        "availability": "available",
                    }
                )
            except StorageError:
                pass  # Missing, denied and temporarily unavailable expose no target details.
        grants.append(grant)
    return MediaReadResult(items=grants)


def scrub_media_state(state: dict) -> dict:
    """Strip media presentation credentials only; preserve conversation and business facts."""

    def clean(value):
        if isinstance(value, list):
            return [clean(item) for item in value]
        if not isinstance(value, dict):
            return value
        result = {}
        for key, item in value.items():
            if key == "media" and isinstance(item, list):
                result[key] = [
                    {
                        field: clean(content)
                        for field, content in asset.items()
                        if field
                        not in {
                            "url",
                            "preview",
                            "previewUrl",
                            "preview_url",
                            "expires_at",
                        }
                    }
                    for asset in item
                    if isinstance(asset, dict)
                ]
            else:
                result[key] = clean(item)
        return result

    return clean(state)


def restore_recommendation_media(session: Session, payload: dict) -> dict:
    """Rehydrate current media references without changing snapshot facts or ranking."""
    import copy

    result = copy.deepcopy(payload)
    listings = list(result.get("search_result", {}).get("listings", []))
    for group in ("confirmed_matches", "needs_confirmation"):
        listings.extend(
            item["listing"]
            for item in result.get(group, [])
            if isinstance(item.get("listing"), dict)
        )
    ids = []
    for listing in listings:
        try:
            ids.append(UUID(str(listing["listing_id"])))
        except (ValueError, KeyError, TypeError):
            listing["media"] = []
    assets = MediaRepository(session).for_listings(ids) if ids else {}
    for listing in listings:
        try:
            current = assets.get(UUID(str(listing["listing_id"])), [])
        except (ValueError, KeyError, TypeError):
            current = []
        listing["media"] = [media_reference(asset) for asset in current]
    return result


def media_reference(asset: ListingMedia) -> dict:
    return {
        "media_id": str(asset.id),
        "media_type": asset.media_type
        or ("video" if asset.content_type.startswith("video/") else "image"),
        "url": None,
        "media_scope": asset.media_scope,
        "source_url": asset.source_url,
    }

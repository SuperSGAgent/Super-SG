from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from api.config import settings
from api.domain.media import MediaReadRequest
from api.security.auth import AuthenticatedPrincipal
from api.services import media
from api.services.media import read_media_urls, scrub_media_state, validate_upload
from api.storage import StorageError, SupabaseObjectStorage


def principal(subject="owner", permissions=()):
    return AuthenticatedPrincipal(subject, {"permissions": list(permissions)})


@pytest.mark.parametrize(
    "actor,perms,linked,status,publication,allowed",
    [
        ("owner", ["listing:intake"], False, None, None, True),
        ("other", ["listing:intake"], False, None, None, False),
        ("reviewer", ["listing:review"], False, None, None, False),
        ("guest", ["listing:search"], False, None, None, False),
        ("owner", ["listing:intake"], True, "unavailable", "archived", True),
        ("reviewer", ["listing:review"], True, "active", "draft", True),
        ("acquirer", ["listing:acquire"], True, "active", "draft", False),
        ("guest", ["listing:search"], True, "active", "published", True),
        ("other", ["listing:search"], True, "active", "archived", False),
        ("other", ["listing:search"], True, "unavailable", "published", False),
        ("other", [], True, "active", "published", False),
    ],
)
def test_authority_matrix(
    monkeypatch, actor, perms, linked, status, publication, allowed
):
    media_id = uuid4()
    asset = SimpleNamespace(
        uploader_user_id="owner",
        storage_backend="supabase",
        storage_bucket=settings.LISTING_MEDIA_BUCKET,
        storage_path="owner/asset",
        content_type="image/png",
    )
    listing = (
        SimpleNamespace(status=status, publication_status=publication)
        if linked
        else None
    )
    repository = SimpleNamespace(
        core=lambda ids: {media_id: (asset, listing)}, staged=lambda ids: {}
    )
    monkeypatch.setattr(media, "MediaRepository", lambda session: repository)
    calls = []

    def sign(**kwargs):
        calls.append(kwargs)
        return "https://storage.example/signed-fixture"

    result = read_media_urls(
        None,
        principal(actor, perms),
        MediaReadRequest(references=[{"id": media_id}]),
        storage=SimpleNamespace(create_signed_url=sign),
    )
    assert (result.items[0].availability == "available") is allowed
    assert bool(calls) is allowed
    if allowed:
        assert calls[0]["expires_in"] <= 300 and result.items[0].expires_at
    else:
        assert result.items[0].url is None and result.items[0].expires_at is None


@pytest.mark.parametrize(
    "backend,bucket",
    [
        ("local_dev", "listing-media"),
        ("unknown", "listing-media"),
        ("supabase", "acquisition-staging"),
    ],
)
def test_unknown_backend_and_bucket_never_signed(monkeypatch, backend, bucket):
    media_id = uuid4()
    asset = SimpleNamespace(
        uploader_user_id="owner",
        storage_backend=backend,
        storage_bucket=bucket,
        storage_path="asset",
        content_type="image/png",
    )
    monkeypatch.setattr(
        media,
        "MediaRepository",
        lambda session: SimpleNamespace(core=lambda ids: {media_id: (asset, None)}),
    )
    result = read_media_urls(
        None,
        principal(permissions=["listing:intake"]),
        MediaReadRequest(references=[{"id": media_id}]),
        storage=object(),
    )
    assert result.items[0].url is None


@pytest.mark.parametrize("mime,allowed", [("image/png", True), ("text/html", False)])
def test_staged_media_requires_reviewer_and_image(monkeypatch, mime, allowed):
    media_id = uuid4()
    monkeypatch.setattr(
        media,
        "MediaRepository",
        lambda session: SimpleNamespace(
            core=lambda ids: {},
            staged=lambda ids: {
                media_id: {
                    "bucket": settings.ACQUISITION_STAGING_BUCKET,
                    "object_path": "media/test",
                    "mime_type": mime,
                }
            },
        ),
    )
    request = MediaReadRequest(references=[{"kind": "staged", "id": media_id}])
    storage = SimpleNamespace(
        create_signed_url=lambda **kw: "https://example.test/short"
    )
    assert (
        read_media_urls(
            None, principal(permissions=["listing:review"]), request, storage=storage
        )
        .items[0]
        .url
        is not None
    ) is allowed
    assert (
        read_media_urls(
            None, principal(permissions=["listing:acquire"]), request, storage=object()
        )
        .items[0]
        .url
        is None
    )


def test_batch_rejects_duplicate_or_unbounded_path_requests():
    media_id = uuid4()
    for references in (
        [],
        [{"id": media_id}] * 2,
        [{"id": uuid4()} for _ in range(101)],
        [{"id": media_id, "path": "another-owner"}],
    ):
        with pytest.raises(ValidationError):
            MediaReadRequest(references=references)


@pytest.mark.parametrize(
    "filename", ["../x.png", "%2Fetc%2Fpasswd", "..", "", "test\x00.png"]
)
def test_upload_filename_cannot_select_storage_path(filename):
    with pytest.raises(media.MediaError):
        validate_upload("image/png", filename)


def test_only_documented_owner_state_is_scrubbed_without_mutation():
    old = {
        "media": [
            {
                "id": "1",
                "preview": "https://host?token=secret",
                "url": "legacy",
                "name": "photo",
            }
        ],
        "messages": [{"content": "keep"}],
    }
    result = scrub_media_state(old)
    assert result["media"] == [{"id": "1", "name": "photo"}]
    assert old["media"][0]["preview"]
    assert result["messages"] == old["messages"]


@pytest.mark.parametrize(
    "signed",
    [
        "https://evil.test/storage/v1/object/sign/photos/x?token=t",
        "//evil.test/x",
        "/object/public/photos/x",
        "/object/sign/photos/other?token=t",
    ],
)
def test_untrusted_signed_response_is_rejected(monkeypatch, signed):
    client = SupabaseObjectStorage("https://storage.test", "backend-only")
    monkeypatch.setattr(client, "require_private", lambda bucket: None)
    monkeypatch.setattr(
        "api.storage.httpx.post",
        lambda *a, **kw: SimpleNamespace(
            status_code=200, json=lambda: {"signedURL": signed}
        ),
    )
    with pytest.raises(StorageError):
        client.create_signed_url(bucket="photos", path="x")


def test_public_bucket_fails_closed(monkeypatch):
    client = SupabaseObjectStorage("https://storage.test", "backend-only")
    monkeypatch.setattr(
        client, "bucket_info", lambda bucket: {"id": bucket, "public": True}
    )
    with pytest.raises(StorageError, match="PUBLIC_BUCKET"):
        client.create_signed_url(bucket="photos", path="x")


@pytest.mark.parametrize(
    "fault",
    ["none", "public", "limit", "mime", "rls_disabled", "client_bypass", "policy"],
)
def test_configuration_check_detects_bucket_and_direct_access_mismatches(fault):
    import runpy
    from contextlib import nullcontext
    from pathlib import Path

    from api.domain.media import CANONICAL_MIME_TYPES, STAGING_MIME_TYPES

    report = runpy.run_path(
        str(Path(__file__).parents[1] / "scripts/configure_media_storage.py")
    )["configuration_report"]

    def bucket_info(bucket):
        core = bucket == settings.LISTING_MEDIA_BUCKET
        return {
            "id": bucket,
            "public": fault == "public",
            "file_size_limit": 1
            if fault == "limit"
            else (50 if core else 20) * 1024 * 1024,
            "allowed_mime_types": []
            if fault == "mime"
            else CANONICAL_MIME_TYPES
            if core
            else STAGING_MIME_TYPES,
        }

    values = iter(
        [
            True,
            fault != "rls_disabled",
            int(fault == "client_bypass"),
            int(fault == "policy"),
        ]
    )
    engine = SimpleNamespace(
        connect=lambda: nullcontext(SimpleNamespace(scalar=lambda query: next(values)))
    )
    result = report(SimpleNamespace(bucket_info=bucket_info), engine)
    assert (result["result"] == "PASS") is (fault == "none")


def test_upload_rejects_unauthenticated_and_guest_before_analysis_or_storage(
    monkeypatch,
):
    from fastapi.testclient import TestClient

    from api.main import app
    from api.routes import owner_listing
    from api.security.auth import verify_access_token

    def unexpected(*args, **kwargs):
        raise AssertionError(
            "Unauthorized uploads must not reach analysis or persistence"
        )

    monkeypatch.setattr(owner_listing, "analyze_media", unexpected)
    monkeypatch.setattr(owner_listing, "store_upload", unexpected)
    client = TestClient(app)
    headers = {
        "Content-Type": "image/png",
        "X-Upload-Session-Id": str(uuid4()),
        "X-Filename": "test.png",
    }
    assert (
        client.post(
            "/api/v1/listing-media", headers=headers, content=b"synthetic"
        ).status_code
        == 401
    )
    app.dependency_overrides[verify_access_token] = lambda: AuthenticatedPrincipal(
        "guest", {"is_anonymous": True, "permissions": ["listing:search"]}
    )
    try:
        assert (
            client.post(
                "/api/v1/listing-media", headers=headers, content=b"synthetic"
            ).status_code
            == 403
        )
    finally:
        app.dependency_overrides.clear()

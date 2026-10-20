"""Real Storage tests: explicit credentials, unique disposable buckets, no business writes."""

import os
import time
from uuid import uuid4

import httpx
import jwt
import pytest

from api.domain.media import CANONICAL_MIME_TYPES, STAGING_MIME_TYPES
from api.storage import StorageError, SupabaseObjectStorage


@pytest.fixture(scope="module")
def isolated_storage():
    url = os.environ["TEST_STORAGE_URL"].rstrip("/")
    key = os.environ["TEST_STORAGE_SERVICE_KEY"]
    headers = {"Authorization": f"Bearer {key}", "apikey": key}
    prefix = "spec035-test-" + uuid4().hex
    names = [prefix + "-core", prefix + "-staging"]
    created = []
    # Read only metadata to prove the running business bucket configuration was untouched.
    before = {
        name: httpx.get(f"{url}/storage/v1/bucket/{name}", headers=headers).json()
        for name in ("listing-media", "acquisition-staging")
    }
    try:
        for name, size, mimes in zip(
            names,
            [50 * 1024 * 1024, 20 * 1024 * 1024],
            [CANONICAL_MIME_TYPES, STAGING_MIME_TYPES],
            strict=True,
        ):
            response = httpx.post(
                f"{url}/storage/v1/bucket",
                headers=headers,
                json={
                    "id": name,
                    "name": name,
                    "public": False,
                    "file_size_limit": size,
                    "allowed_mime_types": mimes,
                },
            )
            assert response.status_code == 200, response.status_code
            created.append(name)
        yield SupabaseObjectStorage(url, key), names, url
    finally:
        for name in reversed(created):
            assert name.startswith(prefix)
            emptied = httpx.post(
                f"{url}/storage/v1/bucket/{name}/empty", headers=headers, json={}
            )
            assert emptied.status_code == 200, emptied.status_code
            deleted = httpx.delete(f"{url}/storage/v1/bucket/{name}", headers=headers)
            assert deleted.status_code == 200, deleted.status_code
        after = {
            name: httpx.get(f"{url}/storage/v1/bucket/{name}", headers=headers).json()
            for name in before
        }
        assert before == after, "Business bucket metadata changed during isolated test"


def test_real_private_storage_direct_access_denied_and_signed_expiry(isolated_storage):
    storage, (core, staging), url = isolated_storage
    content = b"synthetic image bytes"
    stored = storage.put(
        bucket=staging, path="media/test.png", content=content, content_type="image/png"
    )
    copied = storage.copy(
        source_bucket=staging,
        source_path=stored.path,
        destination_bucket=core,
        destination_path="owner/fixture/test.png",
        sha256=stored.sha256,
        byte_size=stored.byte_size,
        content_type=stored.content_type,
    )
    storage.verify(copied)
    anon = os.environ["TEST_STORAGE_ANON_KEY"]
    authenticated = jwt.encode(
        {
            "sub": str(uuid4()),
            "role": "authenticated",
            "aud": "authenticated",
            "iat": int(time.time()),
            "exp": int(time.time()) + 60,
        },
        os.environ["TEST_STORAGE_JWT_SECRET"],
        algorithm="HS256",
    )
    for bucket, path in ((core, copied.path), (staging, stored.path)):
        assert (
            httpx.get(f"{url}/storage/v1/object/public/{bucket}/{path}").status_code
            != 200
        )
        for token in (anon, authenticated):
            headers = {"apikey": anon, "Authorization": f"Bearer {token}"}
            assert (
                httpx.get(
                    f"{url}/storage/v1/object/authenticated/{bucket}/{path}",
                    headers=headers,
                ).status_code
                != 200
            )
            listing = httpx.post(
                f"{url}/storage/v1/object/list/{bucket}",
                headers=headers,
                json={"prefix": path.rsplit("/", 1)[0], "limit": 100},
            )
            assert listing.status_code != 200 or listing.json() == []
            write = httpx.post(
                f"{url}/storage/v1/object/{bucket}/forbidden.png",
                headers=headers | {"Content-Type": "image/png"},
                content=content,
            )
            assert write.status_code not in {200, 201}
    # One-second JWT expiry is second-granularity: a cold CI first read can
    # arrive after expiration. Keep distinct valid/tampered/expired assertions
    # with a bounded window that actually permits the initial read.
    signed = storage.create_signed_url(bucket=core, path=copied.path, expires_in=5)
    response = httpx.get(signed)
    assert response.status_code == 200 and response.content == content
    assert httpx.get(signed.rsplit("=", 1)[0] + "=invalid").status_code != 200
    time.sleep(6.1)
    assert httpx.get(signed).status_code != 200
    with pytest.raises(StorageError):
        storage.create_signed_url(bucket=core, path="missing.png")


def test_real_bucket_check_and_apply_only_isolated_target(isolated_storage):
    storage, (core, _), url = isolated_storage
    info = storage.bucket_info(core)
    assert info["public"] is False and info["file_size_limit"] == 50 * 1024 * 1024
    assert set(info["allowed_mime_types"]) == set(CANONICAL_MIME_TYPES)
    # Simulate accidental public config exclusively on the UUID test bucket.
    response = httpx.put(
        f"{url}/storage/v1/bucket/{core}",
        headers=storage._headers(),
        json={"public": True},
    )
    assert response.status_code == 200
    with pytest.raises(StorageError, match="PUBLIC_BUCKET"):
        storage.create_signed_url(bucket=core, path="owner/fixture/test.png")
    storage.configure_private_bucket(
        core, max_bytes=50 * 1024 * 1024, mime_types=CANONICAL_MIME_TYPES
    )
    assert storage.bucket_info(core)["public"] is False
    video = storage.put(
        bucket=core,
        path="owner/fixture/video.mp4",
        content=b"v" * (21 * 1024 * 1024),
        content_type="video/mp4",
    )
    storage.verify(video)
    for mime in ("image/heic", "image/avif", "video/webm", "video/quicktime"):
        storage.put(
            bucket=core,
            path="owner/fixture/" + mime.replace("/", "-"),
            content=b"synthetic",
            content_type=mime,
        )
    with pytest.raises(StorageError):
        storage.put(
            bucket=core,
            path="owner/fixture/page.html",
            content=b"<html/>",
            content_type="text/html",
        )


def test_real_legacy_copy_verified_before_database_pointer_commit(
    isolated_storage, tmp_path
):
    import hashlib
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session

    from api.persistence.models import ListingMedia
    from api.services.media_migration import (
        apply_migration,
        inventory_owner_orphans,
        plan_migration,
    )

    storage, (core, _), url = isolated_storage
    admin = create_engine(os.environ["TEST_DATABASE_URL"])
    schema = "spec035_media_" + uuid4().hex
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(
        os.environ["TEST_DATABASE_URL"],
        connect_args={"options": f"-csearch_path={schema}"},
    )
    content, media_id = b"synthetic retained local photo", uuid4()
    (tmp_path / "legacy.png").write_bytes(content)
    try:
        script = ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
        with (
            engine.begin() as connection,
            Operations.context(MigrationContext.configure(connection)),
        ):
            for revision in reversed(
                list(script.walk_revisions(base="base", head="20261019_0037"))
            ):
                revision.module.upgrade()
        with Session(engine) as session, session.begin():
            session.add(
                ListingMedia(
                    id=media_id,
                    upload_session_id=uuid4(),
                    uploader_user_id="synthetic-owner",
                    media_type="image",
                    content_type="image/png",
                    original_filename="legacy.png",
                    storage_backend="local_dev",
                    storage_bucket=core,
                    storage_path="legacy.png",
                    sha256=hashlib.sha256(content).hexdigest(),
                    byte_size=len(content),
                )
            )
        with Session(engine) as session:
            manifest = plan_migration(
                session, root=tmp_path, ids=[media_id], target_url=url, bucket=core
            )
        args = {
            "root": tmp_path,
            "manifest": manifest,
            "approved_digest": manifest["digest"],
            "target_url": url,
            "bucket": core,
            "storage": storage,
        }
        assert apply_migration(engine, **args)[0]["status"] == "migrated"
        assert apply_migration(engine, **args)[0]["status"] == "already_migrated"
        with Session(engine) as session:
            row = session.get(ListingMedia, media_id)
            assert (
                row.storage_backend == "supabase"
                and row.uploader_user_id == "synthetic-owner"
            )
            assert (
                storage.download(
                    bucket=core, path=row.storage_path, max_bytes=len(content)
                )
                == content
            )
        with Session(engine) as session:
            report = inventory_owner_orphans(session, storage=storage, bucket=core)
            assert report["partial"] is True
            assert "owner/fixture/test.png" in report["candidates"]
            assert not any(path.startswith("legacy/") for path in report["candidates"])
        assert (tmp_path / "legacy.png").read_bytes() == content
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()

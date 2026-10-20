import hashlib
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from test_owner_listing_postgres import case as owner_case
from test_owner_listing_postgres import engine as owner_engine
from test_owner_listing_postgres import publish, request_for

engine = owner_engine
case = owner_case

from api.config import settings
from api.domain.media import MediaAnalysisResult, MediaError, MediaReadRequest
from api.main import app
from api.persistence.models import Listing, ListingMedia
from api.routes import media as routes
from api.routes import owner_listing
from api.security.auth import (
    AuthenticatedPrincipal,
    authorize_listing_intake,
    verify_access_token,
)
from api.services.media import (
    read_media_urls,
    restore_recommendation_media,
    store_upload,
)
from api.services.media_migration import apply_migration, local_bytes, plan_migration
from api.storage import StorageError


class Storage:
    def __init__(self):
        self.objects = {}

    def put(self, *, bucket, path, content, content_type):
        self.objects.setdefault((bucket, path), content)
        return SimpleNamespace(bucket=bucket, path=path)

    def verify(self, stored):
        assert (
            hashlib.sha256(self.objects[stored.bucket, stored.path]).hexdigest()
            == stored.sha256
        )

    def create_signed_url(self, **kwargs):
        return "https://storage.test/short"


def test_upload_metadata_transaction_and_commit_failure(case):
    storage = Storage()
    with (
        Session(case.engine) as session,
        pytest.raises(SQLAlchemyError),
        session.begin(),
    ):
        row = store_upload(
            session,
            owner=case.owner,
            upload_session_id=uuid4(),
            content=b"fixture",
            content_type="image/png",
            filename="photo.png",
            analysis=None,
            storage=storage,
        )
        media_id = row.id
        raise SQLAlchemyError("commit failed")
    assert (
        len(storage.objects) == 1
    )  # Deliberately retained private orphan, never false success.
    with Session(case.engine) as session:
        assert session.get(ListingMedia, media_id) is None
    with Session(case.engine) as session, session.begin():
        row = store_upload(
            session,
            owner=case.owner,
            upload_session_id=uuid4(),
            content=b"fixture",
            content_type="video/mp4",
            filename="clip.mp4",
            analysis=None,
            storage=storage,
        )
        assert row.storage_backend == "supabase" and row.media_type == "video"
        assert row.sha256 == hashlib.sha256(b"fixture").hexdigest()


def test_storage_failure_writes_no_media(case):
    class Broken:
        def put(self, **kw):
            raise StorageError("STORAGE.FAILED")

    with Session(case.engine) as session, pytest.raises(MediaError), session.begin():
        store_upload(
            session,
            owner=case.owner,
            upload_session_id=uuid4(),
            content=b"fixture",
            content_type="image/png",
            filename="photo.png",
            analysis=None,
            storage=Broken(),
        )


def test_current_publication_and_old_history_cannot_authorize_reads(case):
    request = request_for(case)
    created = publish(case, request)
    with Session(case.engine) as session, session.begin():
        session.get(ListingMedia, request.media_ids[0]).storage_backend = "supabase"
    user = AuthenticatedPrincipal("guest", {"permissions": ["listing:search"]})
    lookup = MediaReadRequest(references=[{"id": request.media_ids[0]}])
    with Session(case.engine) as session:
        assert read_media_urls(session, user, lookup, storage=Storage()).items[0].url
    with Session(case.engine) as session, session.begin():
        session.get(Listing, created.listing_id).publication_status = "archived"
    with Session(case.engine) as session:
        assert (
            read_media_urls(session, user, lookup, storage=Storage()).items[0].url
            is None
        )
        legacy = {
            "search_result": {
                "listings": [
                    {
                        "listing_id": str(created.listing_id),
                        "deterministic_score": "91",
                        "media": [{"url": "http://public.test/private"}],
                    }
                ]
            }
        }
        restored = restore_recommendation_media(session, legacy)
        assert restored["search_result"]["listings"][0]["deterministic_score"] == "91"
        assert restored["search_result"]["listings"][0]["media"][0]["media_id"] == str(
            request.media_ids[0]
        )
        assert "http://public.test" not in str(restored)
        assert "http://public.test" in str(legacy)


def test_migration_dry_run_apply_resume_keeps_owner_publication_identity(
    case, tmp_path
):
    content = b"legacy image fixture"
    request = request_for(case, hashes=(hashlib.sha256(content).hexdigest(),))
    created = publish(case, request)
    with Session(case.engine) as session, session.begin():
        asset = session.get(ListingMedia, request.media_ids[0])
        asset.byte_size = len(content)
        asset.storage_path = "old.png"
    (tmp_path / "old.png").write_bytes(content)
    storage = Storage()
    with Session(case.engine) as session:
        manifest = plan_migration(
            session,
            root=tmp_path,
            ids=request.media_ids,
            target_url="https://storage.test",
            bucket=settings.LISTING_MEDIA_BUCKET,
        )
    assert (
        storage.objects == {} and manifest["payload"]["entries"][0]["status"] == "ready"
    )
    args = {
        "root": tmp_path,
        "manifest": manifest,
        "approved_digest": manifest["digest"],
        "target_url": "https://storage.test",
        "bucket": settings.LISTING_MEDIA_BUCKET,
        "storage": storage,
    }
    assert apply_migration(case.engine, **args)[0]["status"] == "migrated"
    assert apply_migration(case.engine, **args)[0]["status"] == "already_migrated"
    assert (tmp_path / "old.png").read_bytes() == content
    replay = publish(case, request)
    assert replay.replayed and replay.listing_id == created.listing_id
    with pytest.raises(MediaError):
        apply_migration(case.engine, **(args | {"approved_digest": "wrong"}))


@pytest.mark.parametrize(
    "failure", ["missing", "hash", "symlink", "traversal", "directory"]
)
def test_migration_rejects_unsafe_sources(tmp_path, failure):
    content = b"bytes"
    path = "image.png"
    (tmp_path / path).write_bytes(content)
    if failure == "missing":
        path = "absent.png"
    if failure == "hash":
        content = b"other"
    if failure == "symlink":
        (tmp_path / "link").symlink_to(tmp_path / path)
        path = "link"
    if failure == "traversal":
        path = "../image.png"
    if failure == "directory":
        path = "."
    with pytest.raises((OSError, MediaError)):
        local_bytes(
            tmp_path,
            path,
            size=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
        )


def test_read_api_requires_auth_no_store_and_no_static_mount(case, monkeypatch):
    request = request_for(case)
    with Session(case.engine) as session, session.begin():
        session.get(ListingMedia, request.media_ids[0]).storage_backend = "supabase"
    monkeypatch.setattr(routes, "SessionFactory", lambda: Session(case.engine))
    monkeypatch.setattr("api.services.media.storage_client", Storage)
    client = TestClient(app)
    assert client.get("/media/old.png").status_code == 404
    assert (
        client.post(
            "/api/v1/media/read-urls",
            json={"references": [{"id": str(request.media_ids[0])}]},
        ).status_code
        == 401
    )
    app.dependency_overrides[verify_access_token] = lambda: AuthenticatedPrincipal(
        case.owner, {"permissions": ["listing:intake"]}
    )
    try:
        response = client.post(
            "/api/v1/media/read-urls",
            json={"references": [{"id": str(request.media_ids[0])}]},
        )
        assert (
            response.status_code == 200
            and response.headers["cache-control"] == "no-store"
        )
        assert response.json()["items"][0]["availability"] == "available"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "analysis",
    [
        MediaAnalysisResult(analysis="可见沙发", analysis_status="completed"),
        MediaAnalysisResult(
            analysis_status="failed", analysis_error_code="model_unavailable"
        ),
        MediaAnalysisResult(
            analysis_status="unavailable", analysis_error_code="not_configured"
        ),
        MediaAnalysisResult(analysis_status="skipped_too_large"),
    ],
)
def test_upload_http_bounds_and_success(case, monkeypatch, analysis):
    # A normal sessionmaker.begin context yields the Session, not a SessionTransaction.
    from sqlalchemy.orm import sessionmaker

    monkeypatch.setattr(owner_listing, "SessionFactory", sessionmaker(case.engine))
    monkeypatch.setattr(
        owner_listing,
        "analyze_media",
        lambda *a: analysis,
    )
    monkeypatch.setattr("api.services.media.storage_client", Storage)
    monkeypatch.setattr(settings, "MEDIA_MAX_BYTES", 32)
    app.dependency_overrides[authorize_listing_intake] = lambda: AuthenticatedPrincipal(
        case.owner, {}
    )
    try:
        client = TestClient(app)
        headers = {
            "Content-Type": "image/png",
            "X-Upload-Session-Id": str(uuid4()),
            "X-Filename": "photo.png",
        }
        response = client.post(
            "/api/v1/listing-media", headers=headers, content=b"fixture"
        )
        assert response.status_code == 200 and response.json()["url"] is None
        assert response.json()["analysis_status"] == analysis.analysis_status
        assert response.json()["analysis_error_code"] == analysis.analysis_error_code
        with Session(case.engine) as session:
            asset = session.get(ListingMedia, response.json()["id"])
            assert asset is not None and asset.analysis == analysis.analysis
        assert (
            client.post(
                "/api/v1/listing-media", headers=headers, content=b"x" * 33
            ).status_code
            == 413
        )
        assert (
            client.post(
                "/api/v1/listing-media", headers=headers, content=b""
            ).status_code
            == 413
        )
        assert (
            client.post(
                "/api/v1/listing-media",
                headers=headers | {"X-Filename": "../x"},
                content=b"x",
            ).status_code
            == 422
        )
    finally:
        app.dependency_overrides.clear()


def test_migration_conflicts_and_storage_verification_do_not_update_source(
    case, tmp_path
):
    content = b"unchanged source"
    request = request_for(case, hashes=(hashlib.sha256(content).hexdigest(),))
    with Session(case.engine) as session, session.begin():
        asset = session.get(ListingMedia, request.media_ids[0])
        asset.byte_size, asset.storage_path = len(content), "photo.png"
    (tmp_path / "photo.png").write_bytes(content)
    with Session(case.engine) as session:
        manifest = plan_migration(
            session,
            root=tmp_path,
            ids=request.media_ids,
            target_url="https://storage.test",
            bucket=settings.LISTING_MEDIA_BUCKET,
        )
    storage = Storage()
    args = {
        "root": tmp_path,
        "manifest": manifest,
        "approved_digest": manifest["digest"],
        "target_url": "https://storage.test",
        "bucket": settings.LISTING_MEDIA_BUCKET,
        "storage": storage,
    }
    for changes in ({"target_url": "https://wrong.test"}, {"bucket": "other"}):
        with pytest.raises(MediaError):
            apply_migration(case.engine, **(args | changes))

    class Broken(Storage):
        def verify(self, stored):
            raise StorageError("STORAGE.HASH_MISMATCH")

    with pytest.raises(StorageError):
        apply_migration(case.engine, **(args | {"storage": Broken()}))
    with Session(case.engine) as session, session.begin():
        asset = session.get(ListingMedia, request.media_ids[0])
        assert (
            asset.storage_backend == "local_dev" and asset.storage_path == "photo.png"
        )
        asset.uploader_user_id = "changed-owner"
    assert apply_migration(case.engine, **args)[0]["status"] == "conflict"
    assert not storage.objects and (tmp_path / "photo.png").read_bytes() == content


def test_server_task_persistence_strips_signed_urls_at_create_update_and_read(case):
    from api.domain.user_tasks import UserTaskCreate, UserTaskUpdate
    from api.persistence.models import RenterPreferenceMemory, UserTask
    from api.services.user_tasks import UserTaskService

    # This media fixture deliberately stops at0037; task creation now also
    # depends on the additive account-memory table (no legacy migration rewrite).
    RenterPreferenceMemory.__table__.create(case.engine, checkfirst=True)
    state = {"media": [{"id": str(uuid4()), "preview": "https://old?token=secret"}]}
    with Session(case.engine) as session, session.begin():
        service = UserTaskService(session)
        for kind in ("list_property", "find_home"):
            task = service.create(
                case.owner,
                UserTaskCreate(task_type=kind, title="Synthetic", state=state),
            )
            assert "token=" not in str(session.get(UserTask, task.id).state)
            service.update(
                case.owner,
                task.id,
                UserTaskUpdate(expected_revision=task.revision, state=state),
            )
            assert "token=" not in str(session.get(UserTask, task.id).state)
            session.get(UserTask, task.id).state = state
            session.flush()
            assert "token=" not in str(service.get(case.owner, task.id).state)
            assert "token=" in str(
                session.get(UserTask, task.id).state
            )  # Read compatibility is not a bulk data migration.

import httpx
import pytest

from api.acquisition.domain import AcquisitionError
from api.acquisition.storage import SupabaseObjectStorage


def test_content_addressed_duplicate_is_an_idempotent_success(monkeypatch) -> None:
    response = httpx.Response(
        400,
        json={"statusCode": 409, "code": "KeyAlreadyExists", "message": "The resource already exists"},
    )
    monkeypatch.setattr(httpx, "post", lambda *_args, **_kwargs: response)

    stored = SupabaseObjectStorage("http://storage", "service-key").put(
        bucket="acquisition-staging",
        path="media/content.avif",
        content=b"same content",
        content_type="image/avif",
    )

    assert stored.path == "media/content.avif"


def test_unrelated_storage_bad_request_still_fails(monkeypatch) -> None:
    response = httpx.Response(400, json={"code": "InvalidMimeType"})
    monkeypatch.setattr(httpx, "post", lambda *_args, **_kwargs: response)

    with pytest.raises(AcquisitionError, match="storage returned 400"):
        SupabaseObjectStorage("http://storage", "service-key").put(
            bucket="acquisition-staging",
            path="media/content.bin",
            content=b"content",
            content_type="application/octet-stream",
        )

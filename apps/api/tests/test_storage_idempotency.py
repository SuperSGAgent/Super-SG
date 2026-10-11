import pytest

from api.acquisition.storage import SupabaseObjectStorage


@pytest.fixture(autouse=True)
def private_buckets(monkeypatch):
    monkeypatch.setattr(SupabaseObjectStorage, "require_private", lambda self, bucket: None)


class DuplicateResponse:
    status_code = 400

    @staticmethod
    def json() -> dict[str, str]:
        return {
            "statusCode": "409",
            "error": "Duplicate",
            "message": "The resource already exists",
            "code": "KeyAlreadyExists",
        }


def test_content_addressed_put_accepts_supabase_duplicate_response(monkeypatch) -> None:
    monkeypatch.setattr(
        "api.acquisition.storage.httpx.head",
        lambda *_args, **_kwargs: type("MissingResponse", (), {"status_code": 404})(),
    )
    monkeypatch.setattr("api.acquisition.storage.httpx.post", lambda *_args, **_kwargs: DuplicateResponse())
    stored = SupabaseObjectStorage("https://storage.example", "service-secret").put(
        bucket="acquisition-staging", path="raw/hash.html", content=b"same", content_type="text/html"
    )
    assert stored.path == "raw/hash.html"


def test_content_addressed_put_skips_upload_when_object_exists(monkeypatch) -> None:
    monkeypatch.setattr(
        "api.acquisition.storage.httpx.head",
        lambda *_args, **_kwargs: type("ExistingResponse", (), {"status_code": 200})(),
    )

    def unexpected_post(*_args, **_kwargs):
        raise AssertionError("existing content-addressed objects must not be uploaded again")

    monkeypatch.setattr("api.acquisition.storage.httpx.post", unexpected_post)
    stored = SupabaseObjectStorage("https://storage.example", "service-secret").put(
        bucket="acquisition-staging",
        path="raw/hash.html",
        content=b"same",
        content_type="text/html",
    )
    assert stored.sha256


def test_canonical_copy_accepts_supabase_duplicate_response(monkeypatch) -> None:
    monkeypatch.setattr("api.acquisition.storage.httpx.post", lambda *_args, **_kwargs: DuplicateResponse())
    stored = SupabaseObjectStorage("https://storage.example", "service-secret").copy(
        source_bucket="acquisition-staging", source_path="media/hash.avif",
        destination_bucket="listing-media", destination_path="listings/1/hash",
        sha256="a" * 64, byte_size=4, content_type="image/avif",
    )
    assert stored.bucket == "listing-media"

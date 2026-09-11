from api.acquisition.storage import SupabaseObjectStorage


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
    monkeypatch.setattr("api.acquisition.storage.httpx.post", lambda *_args, **_kwargs: DuplicateResponse())
    stored = SupabaseObjectStorage("https://storage.example", "service-secret").put(
        bucket="acquisition-staging", path="raw/hash.html", content=b"same", content_type="text/html"
    )
    assert stored.path == "raw/hash.html"


def test_canonical_copy_accepts_supabase_duplicate_response(monkeypatch) -> None:
    monkeypatch.setattr("api.acquisition.storage.httpx.post", lambda *_args, **_kwargs: DuplicateResponse())
    stored = SupabaseObjectStorage("https://storage.example", "service-secret").copy(
        source_bucket="acquisition-staging", source_path="media/hash.avif",
        destination_bucket="listing-media", destination_path="listings/1/hash",
        sha256="a" * 64, byte_size=4, content_type="image/avif",
    )
    assert stored.bucket == "listing-media"

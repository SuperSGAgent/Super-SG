import hashlib
from typing import Protocol
from urllib.parse import quote, urlsplit

import httpx

from api.domain.media import StoredObject


class StorageError(RuntimeError):
    def __init__(self, code: str, message: str = "", *, retryable: bool = False):
        super().__init__(code)
        self.code = code
        self.retryable = retryable


def _is_duplicate(response: httpx.Response) -> bool:
    if response.status_code not in {400, 409}:
        return False
    try:
        payload = response.json()
    except ValueError:
        return response.status_code == 409
    return isinstance(payload, dict) and (
        payload.get("error") == "Duplicate" or payload.get("code") == "KeyAlreadyExists"
    )


class ObjectStorage(Protocol):
    def put(
        self, *, bucket: str, path: str, content: bytes, content_type: str
    ) -> StoredObject: ...

    def copy(
        self,
        *,
        source_bucket: str,
        source_path: str,
        destination_bucket: str,
        destination_path: str,
        sha256: str,
        byte_size: int,
        content_type: str,
    ) -> StoredObject: ...


class SupabaseObjectStorage:
    error_type = StorageError

    def __init__(self, base_url: str, service_key: str) -> None:
        self._base_url = base_url.rstrip("/")
        self._service_key = service_key
        self._known_objects: set[tuple[str, str]] = set()

    def put(
        self, *, bucket: str, path: str, content: bytes, content_type: str
    ) -> StoredObject:
        if not self._base_url or not self._service_key:
            raise self.error_type(
                "STORAGE.UNAVAILABLE", "staging storage is not configured"
            )
        self.require_private(bucket)
        self.validate_path(path)
        digest = hashlib.sha256(content).hexdigest()
        object_key = (bucket, path)
        if object_key in self._known_objects:
            return StoredObject(
                bucket=bucket,
                path=path,
                sha256=digest,
                byte_size=len(content),
                content_type=content_type,
            )
        headers = {
            "Authorization": f"Bearer {self._service_key}",
            "apikey": self._service_key,
        }
        # Paths are content-addressed. Avoid uploading an object that a previous
        # job/pass has already stored: large duplicate uploads can take long
        # enough for the worker lease or HTTP request to time out.
        try:
            existing = httpx.head(
                f"{self._base_url}/storage/v1/object/authenticated/{quote(bucket, safe='')}/{quote(path, safe='/')}",
                headers=headers,
                timeout=20,
            )
        except httpx.TransportError:
            existing = None
        if existing is not None and existing.status_code == 200:
            self._known_objects.add(object_key)
            return StoredObject(
                bucket=bucket,
                path=path,
                sha256=digest,
                byte_size=len(content),
                content_type=content_type,
            )
        if existing is not None and existing.status_code in {401, 403}:
            raise self.error_type(
                "STORAGE.FAILED",
                f"storage existence check returned {existing.status_code}",
                retryable=False,
            )
        try:
            response = httpx.post(
                f"{self._base_url}/storage/v1/object/{quote(bucket, safe='')}/{quote(path, safe='/')}",
                content=content,
                headers={
                    **headers,
                    "Content-Type": content_type,
                    "x-upsert": "false",
                },
                timeout=60,
            )
        except httpx.TransportError as exc:
            raise self.error_type(
                "STORAGE.FAILED", "storage transport failed", retryable=True
            ) from exc
        # Object paths are content-addressed. A conflict is an idempotent resume.
        if response.status_code not in {200, 201} and not _is_duplicate(response):
            raise self.error_type(
                "STORAGE.FAILED",
                f"storage returned {response.status_code}",
                retryable=response.status_code >= 500,
            )
        self._known_objects.add(object_key)
        return StoredObject(
            bucket=bucket,
            path=path,
            sha256=digest,
            byte_size=len(content),
            content_type=content_type,
        )

    def create_signed_url(
        self, *, bucket: str, path: str, expires_in: int = 300
    ) -> str:
        """Create a short-lived read URL without exposing the storage service key."""
        if not self._base_url or not self._service_key:
            raise self.error_type(
                "STORAGE.UNAVAILABLE", "staging storage is not configured"
            )
        self.require_private(bucket)
        self.validate_path(path)
        if not 1 <= expires_in <= 300:
            raise self.error_type("STORAGE.INVALID_TTL", "invalid expiry")
        encoded_bucket = quote(bucket, safe="")
        encoded_path = quote(path, safe="/")
        try:
            response = httpx.post(
                f"{self._base_url}/storage/v1/object/sign/{encoded_bucket}/{encoded_path}",
                json={"expiresIn": expires_in},
                headers={
                    "Authorization": f"Bearer {self._service_key}",
                    "apikey": self._service_key,
                },
                timeout=10,
            )
        except httpx.TransportError as exc:
            raise self.error_type(
                "STORAGE.FAILED", "storage transport failed", retryable=True
            ) from exc
        if response.status_code != 200:
            raise self.error_type(
                "STORAGE.FAILED",
                f"storage returned {response.status_code}",
                retryable=response.status_code >= 500,
            )
        try:
            payload = response.json()
            signed_url = payload.get("signedURL") or payload.get("signedUrl")
            if not isinstance(signed_url, str) or not signed_url:
                raise ValueError
            if signed_url.startswith("/object/sign/"):
                signed_url = f"{self._base_url}/storage/v1{signed_url}"
            parsed = urlsplit(signed_url)
            origin = urlsplit(self._base_url)
            expected = (
                f"{origin.path}/storage/v1/object/sign/{encoded_bucket}/{encoded_path}"
            )
            if (
                (parsed.scheme, parsed.netloc) != (origin.scheme, origin.netloc)
                or parsed.path != expected
                or parsed.fragment
                or not parsed.query.startswith("token=")
            ):
                raise ValueError
            return signed_url
        except (ValueError, AttributeError) as exc:
            raise self.error_type("STORAGE.FAILED", "invalid signed response") from exc

    def copy(
        self,
        *,
        source_bucket: str,
        source_path: str,
        destination_bucket: str,
        destination_path: str,
        sha256: str,
        byte_size: int,
        content_type: str,
    ) -> StoredObject:
        """Copy a private staged object into the canonical media bucket."""
        if not self._base_url or not self._service_key:
            raise self.error_type("STORAGE.UNAVAILABLE", "storage is not configured")
        self.require_private(source_bucket)
        self.require_private(destination_bucket)
        self.validate_path(source_path)
        self.validate_path(destination_path)
        try:
            response = httpx.post(
                f"{self._base_url}/storage/v1/object/copy",
                json={
                    "bucketId": source_bucket,
                    "sourceKey": source_path,
                    "destinationBucket": destination_bucket,
                    "destinationKey": destination_path,
                },
                headers={
                    "Authorization": f"Bearer {self._service_key}",
                    "apikey": self._service_key,
                },
                timeout=30,
            )
        except httpx.TransportError as exc:
            raise self.error_type(
                "STORAGE.FAILED", "storage transport failed", retryable=True
            ) from exc
        if response.status_code not in {200, 201} and not _is_duplicate(response):
            raise self.error_type(
                "STORAGE.FAILED",
                f"storage returned {response.status_code}",
                retryable=response.status_code >= 500,
            )
        return StoredObject(
            bucket=destination_bucket,
            path=destination_path,
            sha256=sha256,
            byte_size=byte_size,
            content_type=content_type,
        )

    def _headers(self) -> dict[str, str]:
        if not self._base_url or not self._service_key:
            raise self.error_type("STORAGE.UNAVAILABLE", "storage unavailable")
        parsed = urlsplit(self._base_url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise self.error_type("STORAGE.UNAVAILABLE", "invalid endpoint")
        return {
            "Authorization": f"Bearer {self._service_key}",
            "apikey": self._service_key,
        }

    def validate_path(self, path: str) -> None:
        if (
            not path
            or len(path) > 1024
            or any(part in {"", ".", ".."} for part in path.split("/"))
            or any(c in path for c in "\\\x00?#%")
        ):
            raise self.error_type("STORAGE.INVALID_PATH")

    def bucket_info(self, bucket: str) -> dict:
        self.validate_path(bucket)
        if "/" in bucket:
            raise self.error_type("STORAGE.INVALID_BUCKET", "invalid bucket")
        try:
            response = httpx.get(
                f"{self._base_url}/storage/v1/bucket/{quote(bucket, safe='')}",
                headers=self._headers(),
                timeout=10,
            )
            if response.status_code != 200:
                raise self.error_type("STORAGE.UNAVAILABLE", "bucket unavailable")
            payload = response.json()
            if not isinstance(payload, dict) or payload.get("id") != bucket:
                raise ValueError
            return payload
        except (httpx.TransportError, ValueError) as exc:
            raise self.error_type("STORAGE.UNAVAILABLE", "bucket unavailable") from exc

    def require_private(self, bucket: str) -> None:
        # Workers may retain adapters for hours. Recheck runtime privacy on every operation.
        if self.bucket_info(bucket).get("public") is not False:
            raise self.error_type("STORAGE.PUBLIC_BUCKET", "private bucket required")

    def download(self, *, bucket: str, path: str, max_bytes: int) -> bytes:
        self.require_private(bucket)
        self.validate_path(path)
        try:
            with httpx.stream(
                "GET",
                f"{self._base_url}/storage/v1/object/authenticated/{quote(bucket, safe='')}/{quote(path, safe='/')}",
                headers=self._headers(),
                timeout=30,
            ) as response:
                if response.status_code != 200:
                    raise self.error_type("STORAGE.UNAVAILABLE", "object unavailable")
                parts, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise self.error_type("STORAGE.SIZE_MISMATCH", "size mismatch")
                    parts.append(chunk)
                return b"".join(parts)
        except httpx.TransportError as exc:
            raise self.error_type("STORAGE.UNAVAILABLE", "download failed") from exc

    def verify(self, stored: StoredObject) -> None:
        content = self.download(
            bucket=stored.bucket, path=stored.path, max_bytes=stored.byte_size
        )
        if (
            len(content) != stored.byte_size
            or hashlib.sha256(content).hexdigest() != stored.sha256
        ):
            raise self.error_type("STORAGE.HASH_MISMATCH", "content mismatch")

    def configure_private_bucket(
        self, bucket: str, *, max_bytes: int, mime_types: list[str]
    ) -> None:
        self.bucket_info(bucket)  # Existing, explicitly selected bucket only.
        try:
            response = httpx.put(
                f"{self._base_url}/storage/v1/bucket/{quote(bucket, safe='')}",
                headers=self._headers(),
                json={
                    "public": False,
                    "file_size_limit": max_bytes,
                    "allowed_mime_types": mime_types,
                },
                timeout=10,
            )
            if response.status_code != 200:
                raise self.error_type("STORAGE.CONFIG_FAILED", "configuration failed")
            self.require_private(bucket)
        except httpx.TransportError as exc:
            raise self.error_type(
                "STORAGE.CONFIG_FAILED", "configuration failed"
            ) from exc

    def list_objects(self, *, bucket: str, prefix: str, limit: int) -> list[dict]:
        self.require_private(bucket)
        self.validate_path(prefix)
        if not 1 <= limit <= 100:
            raise self.error_type("STORAGE.INVALID_LIMIT", "invalid limit")
        try:
            response = httpx.post(
                f"{self._base_url}/storage/v1/object/list/{quote(bucket, safe='')}",
                headers=self._headers(),
                json={
                    "prefix": prefix,
                    "limit": limit,
                    "offset": 0,
                    "sortBy": {"column": "name", "order": "asc"},
                },
                timeout=10,
            )
            if response.status_code != 200 or not isinstance(
                rows := response.json(), list
            ):
                raise self.error_type("STORAGE.UNAVAILABLE", "listing failed")
            for row in rows:
                self.validate_path(row["name"])
                if "/" in row["name"]:
                    raise self.error_type("STORAGE.INVALID_PATH", "invalid object name")
            return rows
        except (httpx.TransportError, ValueError, KeyError, TypeError) as exc:
            raise self.error_type("STORAGE.UNAVAILABLE", "listing failed") from exc

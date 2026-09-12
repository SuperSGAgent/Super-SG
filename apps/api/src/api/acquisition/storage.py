import hashlib
from typing import Protocol
from urllib.parse import quote

import httpx

from api.acquisition.domain import AcquisitionError, StoredObject


def _is_duplicate(response: httpx.Response) -> bool:
    if response.status_code not in {400, 409}:
        return False
    try:
        payload = response.json()
    except ValueError:
        return response.status_code == 409
    return payload.get("error") == "Duplicate" or payload.get("code") == "KeyAlreadyExists"


class ObjectStorage(Protocol):
    def put(self, *, bucket: str, path: str, content: bytes, content_type: str) -> StoredObject: ...

    def copy(self, *, source_bucket: str, source_path: str, destination_bucket: str, destination_path: str, sha256: str, byte_size: int, content_type: str) -> StoredObject: ...


class SupabaseObjectStorage:
    def __init__(self, base_url: str, service_key: str) -> None:
        self._base_url = base_url.rstrip("/")
        self._service_key = service_key
        self._known_objects: set[tuple[str, str]] = set()

    def put(self, *, bucket: str, path: str, content: bytes, content_type: str) -> StoredObject:
        if not self._base_url or not self._service_key:
            raise AcquisitionError("STORAGE.UNAVAILABLE", "staging storage is not configured")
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
                f"{self._base_url}/storage/v1/object/authenticated/{bucket}/{path}",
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
            raise AcquisitionError(
                "STORAGE.FAILED",
                f"storage existence check returned {existing.status_code}",
                retryable=False,
            )
        try:
            response = httpx.post(
                f"{self._base_url}/storage/v1/object/{bucket}/{path}",
                content=content,
                headers={
                    **headers,
                    "Content-Type": content_type,
                    "x-upsert": "false",
                },
                timeout=60,
            )
        except httpx.TransportError as exc:
            raise AcquisitionError("STORAGE.FAILED", str(exc), retryable=True) from exc
        # Object paths are content-addressed. A conflict is an idempotent resume.
        if response.status_code not in {200, 201} and not _is_duplicate(response):
            raise AcquisitionError("STORAGE.FAILED", f"storage returned {response.status_code}", retryable=response.status_code >= 500)
        self._known_objects.add(object_key)
        return StoredObject(bucket=bucket, path=path, sha256=digest, byte_size=len(content), content_type=content_type)

    def create_signed_url(self, *, bucket: str, path: str, expires_in: int = 300) -> str:
        """Create a short-lived read URL without exposing the storage service key."""
        if not self._base_url or not self._service_key:
            raise AcquisitionError("STORAGE.UNAVAILABLE", "staging storage is not configured")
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
            raise AcquisitionError("STORAGE.FAILED", str(exc), retryable=True) from exc
        if response.status_code != 200:
            raise AcquisitionError(
                "STORAGE.FAILED",
                f"storage returned {response.status_code}",
                retryable=response.status_code >= 500,
            )
        signed_url = response.json().get("signedURL") or response.json().get("signedUrl")
        if not isinstance(signed_url, str) or not signed_url:
            raise AcquisitionError("STORAGE.FAILED", "storage did not return a signed URL")
        if signed_url.startswith(("http://", "https://")):
            return signed_url
        return f"{self._base_url}/storage/v1{signed_url if signed_url.startswith('/') else f'/{signed_url}'}"

    def copy(self, *, source_bucket: str, source_path: str, destination_bucket: str, destination_path: str, sha256: str, byte_size: int, content_type: str) -> StoredObject:
        """Copy a private staged object into the canonical media bucket."""
        if not self._base_url or not self._service_key:
            raise AcquisitionError("STORAGE.UNAVAILABLE", "storage is not configured")
        try:
            response = httpx.post(
                f"{self._base_url}/storage/v1/object/copy",
                json={
                    "bucketId": source_bucket,
                    "sourceKey": source_path,
                    "destinationBucket": destination_bucket,
                    "destinationKey": destination_path,
                },
                headers={"Authorization": f"Bearer {self._service_key}", "apikey": self._service_key},
                timeout=30,
            )
        except httpx.TransportError as exc:
            raise AcquisitionError("STORAGE.FAILED", str(exc), retryable=True) from exc
        if response.status_code not in {200, 201} and not _is_duplicate(response):
            raise AcquisitionError("STORAGE.FAILED", f"storage returned {response.status_code}", retryable=response.status_code >= 500)
        return StoredObject(bucket=destination_bucket, path=destination_path, sha256=sha256, byte_size=byte_size, content_type=content_type)

import hashlib
from typing import Protocol

import httpx

from api.acquisition.domain import AcquisitionError, StoredObject


class ObjectStorage(Protocol):
    def put(self, *, bucket: str, path: str, content: bytes, content_type: str) -> StoredObject: ...


class SupabaseObjectStorage:
    def __init__(self, base_url: str, service_key: str) -> None:
        self._base_url = base_url.rstrip("/")
        self._service_key = service_key

    def put(self, *, bucket: str, path: str, content: bytes, content_type: str) -> StoredObject:
        if not self._base_url or not self._service_key:
            raise AcquisitionError("STORAGE.UNAVAILABLE", "staging storage is not configured")
        digest = hashlib.sha256(content).hexdigest()
        try:
            response = httpx.post(
                f"{self._base_url}/storage/v1/object/{bucket}/{path}",
                content=content,
                headers={
                    "Authorization": f"Bearer {self._service_key}",
                    "apikey": self._service_key,
                    "Content-Type": content_type,
                    "x-upsert": "false",
                },
                timeout=30,
            )
        except httpx.TransportError as exc:
            raise AcquisitionError("STORAGE.FAILED", str(exc), retryable=True) from exc
        # Object paths are content-addressed. A conflict is an idempotent resume.
        # Supabase Storage currently wraps its internal 409 as HTTP 400 while
        # retaining the stable KeyAlreadyExists error code in the JSON body.
        duplicate = False
        if response.status_code == 400:
            try:
                duplicate = response.json().get("code") == "KeyAlreadyExists"
            except ValueError:
                pass
        if response.status_code not in {200, 201, 409} and not duplicate:
            raise AcquisitionError("STORAGE.FAILED", f"storage returned {response.status_code}", retryable=response.status_code >= 500)
        return StoredObject(bucket=bucket, path=path, sha256=digest, byte_size=len(content), content_type=content_type)

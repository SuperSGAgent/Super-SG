from typing import Protocol

import httpx

from api.acquisition.domain import AcquisitionError, FetchResponse


class Executor(Protocol):
    def fetch(self, url: str) -> FetchResponse: ...


class BrowserExecutor(Protocol):
    """Extension seam; no production browser implementation is enabled in SPEC-013."""

    def fetch_rendered(self, url: str) -> FetchResponse: ...


class HttpExecutor:
    def __init__(self, *, timeout_seconds: float = 20, client: httpx.Client | None = None) -> None:
        self._timeout = timeout_seconds
        self._client = client

    def fetch(self, url: str) -> FetchResponse:
        try:
            response = self._client.get(url) if self._client else httpx.get(
                url,
                timeout=self._timeout,
                follow_redirects=False,
                headers={"User-Agent": "SuperSG-Acquisition/1.0 (+administrator-initiated)"},
            )
        except httpx.TransportError as exc:
            raise AcquisitionError("TRANSPORT.FAILED", str(exc), retryable=True) from exc
        if response.status_code in {401, 403, 407, 429}:
            raise AcquisitionError("TRANSPORT.AUTH_OR_VERIFICATION", f"source returned {response.status_code}", retryable=response.status_code == 429)
        if 300 <= response.status_code < 400:
            raise AcquisitionError("TRANSPORT.REDIRECT_BLOCKED", "redirects are not followed; adapter must validate every URL")
        if response.status_code >= 500:
            raise AcquisitionError("TRANSPORT.FAILED", f"source returned {response.status_code}", retryable=True)
        if response.status_code >= 400:
            raise AcquisitionError("TRANSPORT.REJECTED", f"source returned {response.status_code}")
        content_type = response.headers.get("content-type", "application/octet-stream").split(";", 1)[0].strip().lower()
        return FetchResponse(url=str(response.url), status_code=response.status_code, content=response.content, content_type=content_type, headers=dict(response.headers))

"""Personal local-plan transport. Not a shared production billing provider."""

from __future__ import annotations

import fcntl
import json
import logging
import os
import stat
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import jwt

from api.config import settings
from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
    ModelEndpoint,
)

ORIGIN = "https://api.openai.com/v1"
TOKEN_ENDPOINT = "https://auth.openai.com/api/accounts/oauth/token"
logger = logging.getLogger(__name__)


def _fail(code: LLMErrorCode = LLMErrorCode.NOT_CONFIGURED) -> LLMRuntimeError:
    # Never include upstream bodies, credential paths or token values.
    return LLMRuntimeError(code)


def _read_private(path: Path) -> dict[str, Any]:
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor) as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_size > 65_536
        ):
            raise _fail()
        record = json.load(stream)
    if not isinstance(record, dict):
        raise _fail()
    return record


@contextmanager
def _credential_lock(path: Path, timeout: float):
    descriptor = os.open(
        str(path) + ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(descriptor, "w") as lock:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise _fail(LLMErrorCode.TIMEOUT) from None
                time.sleep(0.02)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _replace_private(path: Path, record: dict[str, Any]) -> None:
    descriptor, name = tempfile.mkstemp(prefix=".plan-token-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump(record, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _validate_record(record: dict[str, Any]) -> None:
    scope = record.get("scope", "")
    if not isinstance(scope, str):
        raise _fail(LLMErrorCode.AUTHENTICATION_FAILED)
    scopes = scope.split()
    if (
        "chatgpt.tokens.use.direct" not in scopes
        or not record.get("subject")
        or not str(record.get("client_id", "")).startswith("oaiapp_")
        or not record.get("access_token")
    ):
        raise _fail(LLMErrorCode.AUTHENTICATION_FAILED)


def assert_membership_configured(endpoint: ModelEndpoint) -> None:
    """Same transport boundary for admission and execution; no credential output."""
    if (
        not endpoint.membership_authorized
        or not settings.CHATGPT_PLAN_LOCAL_ENABLED
        or settings.APP_ENV not in {"local", "development", "test"}
        or not settings.CHATGPT_PLAN_CREDENTIALS_FILE
        or endpoint.provider_type != "openai"
        or endpoint.base_url != ORIGIN
        or endpoint.api_key_env is not None
        or endpoint.api_key
    ):
        raise _fail()


def assert_membership_credentials_ready() -> None:
    """Read-only local credential admission; never refresh or test upstream."""
    try:
        record = _read_private(Path(settings.CHATGPT_PLAN_CREDENTIALS_FILE).expanduser())
        _validate_record(record)
        expires = float(record["saved_at"]) + float(record["expires_in"])
        if not time.time() + 90 < expires and not record.get("refresh_token"):
            raise _fail(LLMErrorCode.AUTHENTICATION_FAILED)
    except (OSError, ValueError, TypeError, KeyError):
        raise _fail() from None


def _access_token(timeout: float) -> str:
    path = Path(settings.CHATGPT_PLAN_CREDENTIALS_FILE).expanduser()
    try:
        with _credential_lock(path, timeout):
            record = _read_private(path)
            _validate_record(record)
            expires = float(record["saved_at"]) + float(record["expires_in"])
            if time.time() + 90 < expires:
                return str(record["access_token"])
            if not record.get("refresh_token"):
                raise _fail(LLMErrorCode.AUTHENTICATION_FAILED)
            with httpx.Client(timeout=timeout, follow_redirects=False) as client:
                response = client.post(
                    TOKEN_ENDPOINT,
                    data={
                        "grant_type": "refresh_token",
                        "client_id": record["client_id"],
                        "refresh_token": record["refresh_token"],
                        "resource": ORIGIN,
                    },
                )
                if response.status_code != 200:
                    raise _fail(LLMErrorCode.AUTHENTICATION_FAILED)
                update = response.json()
                if not isinstance(update, dict):
                    raise _fail(LLMErrorCode.AUTHENTICATION_FAILED)
                refreshed = {**record, **update, "saved_at": time.time()}
                # These are local authorization boundaries, not token-response fields.
                refreshed["subject"] = record["subject"]
                refreshed["client_id"] = record["client_id"]
                _validate_record(refreshed)
                if not update.get("access_token") or not update.get("expires_in"):
                    raise _fail(LLMErrorCode.AUTHENTICATION_FAILED)
                if update.get("id_token"):
                    keys = jwt.PyJWKClient(
                        "https://auth.openai.com/.well-known/jwks.json"
                    )
                    signing = keys.get_signing_key_from_jwt(update["id_token"])
                    claims = jwt.decode(
                        update["id_token"],
                        signing.key,
                        algorithms=["RS256"],
                        audience=record["client_id"],
                        issuer="https://auth.openai.com",
                        options={"require": ["exp", "iss", "aud", "sub"]},
                    )
                    if claims["sub"] != record["subject"]:
                        raise _fail(LLMErrorCode.AUTHENTICATION_FAILED)
                _replace_private(path, refreshed)
                return str(refreshed["access_token"])
    except LLMRuntimeError:
        raise
    except (OSError, ValueError, TypeError, KeyError, jwt.PyJWTError) as exc:
        raise _fail(LLMErrorCode.AUTHENTICATION_FAILED) from exc


def _terminal_result(
    body: dict[str, Any],
    endpoint: ModelEndpoint,
    limit: int,
    request_id: str | None,
    stream_text: str = "",
) -> GenerationResult:
    if body.get("status") != "completed":
        raise _fail(LLMErrorCode.MALFORMED_RESPONSE)
    pieces = []
    for item in body.get("output", []):
        if item.get("type") != "message":
            continue
        for block in item.get("content", []):
            if block.get("type") == "refusal":
                raise _fail(LLMErrorCode.CAPABILITY_UNSUPPORTED)
            if block.get("type") == "output_text":
                pieces.append(block["text"])
    content = "".join(pieces) or stream_text
    if pieces and stream_text and content != stream_text:
        raise _fail(LLMErrorCode.MALFORMED_RESPONSE)
    usage = body.get("usage") or {}
    output_tokens = usage.get("output_tokens")
    if (
        not content.strip()
        or len(content) > limit * 16
        or (isinstance(output_tokens, int) and output_tokens > limit)
    ):
        raise _fail(LLMErrorCode.MALFORMED_RESPONSE)

    def number(key: str) -> int | None:
        value = usage.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    return GenerationResult(
        content=content,
        model=str(body.get("model") or endpoint.model),
        usage=GenerationUsage(
            number("input_tokens"), number("output_tokens"), number("total_tokens")
        ),
        provider_request_id=request_id,
    )


def generate_membership_response(
    endpoint: ModelEndpoint,
    *,
    messages: list[dict[str, Any]],
    max_output_tokens: int,
    timeout_seconds: float,
    response_format: dict[str, Any] | None = None,
    reasoning_effort: str | None = None,
) -> GenerationResult:
    assert_membership_configured(endpoint)
    if max_output_tokens <= 0 or max_output_tokens > 4000:
        raise _fail(LLMErrorCode.CAPABILITY_UNSUPPORTED)
    payload: dict[str, Any] = {
        "model": endpoint.model,
        "store": False,
        "stream": True,
        "input": [
            {
                **message,
                "role": "developer" if message["role"] == "system" else message["role"],
            }
            for message in messages
        ],
    }
    if reasoning_effort is not None:
        if reasoning_effort not in {"low", "medium", "high", "xhigh", "max"}:
            raise _fail(LLMErrorCode.CAPABILITY_UNSUPPORTED)
        payload["reasoning"] = {"effort": reasoning_effort}
    if response_format is not None:
        if response_format["type"] == "json_schema":
            payload["text"] = {
                "format": {"type": "json_schema", **response_format["json_schema"]}
            }
        else:
            payload["text"] = {"format": {"type": "json_object"}}
    deadline = time.monotonic() + timeout_seconds
    phase = "credentials"
    final = None

    def record_timeout(kind: str) -> None:
        # Diagnostic evidence only: a validated frame is not acceptance of the
        # complete stream. Never log credentials, exception text or user content.
        remaining_seconds = round(max(0.0, deadline - time.monotonic()), 3)
        diagnostic = {
            "transport_phase": phase,
            "validated_terminal_seen": final is not None,
            "remaining_seconds": remaining_seconds,
            "timeout_kind": kind,
        }
        logger.warning("membership_transport_timeout %s", json.dumps(diagnostic), extra=diagnostic)

    try:
        token = _access_token(timeout_seconds)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise _fail(LLMErrorCode.TIMEOUT)
        phase = "response_headers"
        with (
            httpx.Client(timeout=remaining, follow_redirects=False) as client,
            client.stream(
                "POST",
                ORIGIN + "/responses",
                headers={"Authorization": "Bearer " + token},
                json=payload,
            ) as response,
        ):
            if response.status_code in {401, 403}:
                raise _fail(LLMErrorCode.AUTHENTICATION_FAILED)
            if response.status_code == 429:
                raise _fail(LLMErrorCode.RATE_LIMITED)
            if response.status_code != 200:
                raise _fail(LLMErrorCode.UPSTREAM_FAILED)
            phase = "response_stream"
            data: list[str] = []
            size = 0
            text_size = 0
            text_parts: list[str] = []
            for line in response.iter_lines():
                size += len(line)
                if time.monotonic() > deadline:
                    raise _fail(LLMErrorCode.TIMEOUT)
                if size > 2_000_000:
                    raise _fail(LLMErrorCode.MALFORMED_RESPONSE)
                if line.startswith("data:"):
                    data.append(line[5:].lstrip())
                elif line == "" and data:
                    raw = "\n".join(data)
                    data.clear()
                    if raw == "[DONE]":
                        continue
                    event = json.loads(raw)
                    kind = event.get("type")
                    if kind == "response.output_text.delta":
                        delta = event.get("delta", "")
                        text_size += len(delta)
                        text_parts.append(delta)
                        if text_size > max_output_tokens * 16:
                            raise _fail(LLMErrorCode.MALFORMED_RESPONSE)
                    if kind in {"error", "response.failed"}:
                        error = (
                            event.get("response", {}).get("error")
                            or event.get("error")
                            or event
                        )
                        code = str(error.get("code") or "")
                        raise _fail(
                            LLMErrorCode.RATE_LIMITED
                            if code.startswith("subscription_sharing_usage_")
                            else LLMErrorCode.UPSTREAM_FAILED
                        )
                    if kind in {"response.incomplete", "response.refusal.delta"}:
                        raise _fail(LLMErrorCode.MALFORMED_RESPONSE)
                    if kind == "response.completed":
                        if final is not None:
                            raise _fail(LLMErrorCode.MALFORMED_RESPONSE)
                        final = _terminal_result(
                            event["response"],
                            endpoint,
                            max_output_tokens,
                            response.headers.get("x-request-id"),
                            "".join(text_parts),
                        )
            if final is None or data:
                raise _fail(LLMErrorCode.MALFORMED_RESPONSE)
            phase = "stream_close"
            return final
    except LLMRuntimeError as exc:
        if exc.code == LLMErrorCode.TIMEOUT:
            record_timeout("deadline")
        raise
    except httpx.TimeoutException as exc:
        kind = next((name for cls, name in (
            (httpx.ReadTimeout, "read"), (httpx.ConnectTimeout, "connect"),
            (httpx.WriteTimeout, "write"), (httpx.PoolTimeout, "pool"),
        ) if isinstance(exc, cls)), "transport")
        record_timeout(kind)
        raise _fail(LLMErrorCode.TIMEOUT) from exc
    except httpx.RequestError as exc:
        raise _fail(LLMErrorCode.UPSTREAM_FAILED) from exc
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise _fail(LLMErrorCode.MALFORMED_RESPONSE) from exc

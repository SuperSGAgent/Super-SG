import io
import json
from urllib.error import HTTPError, URLError

import pytest

from api.config import settings
from api.services import media_analysis as service


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setattr(settings, "LLM_VISION_MODEL", "qwen3-vl-plus")
    monkeypatch.setattr(settings, "LLM_API_BASE_URL", "https://vision.example/v1")
    monkeypatch.setattr(settings, "LLM_API_KEY_ENV", "VISION_TEST_KEY")
    monkeypatch.setenv("VISION_TEST_KEY", "secret-test-key")
    monkeypatch.setattr(settings, "LLM_TIMEOUT_SECONDS", 20)
    monkeypatch.setattr(settings, "MEDIA_ANALYSIS_MAX_BYTES", 100)


@pytest.mark.parametrize("kind,mime", [("image", "image/png"), ("video", "video/mp4")])
def test_real_payload_shape_and_nonempty_description(monkeypatch, kind, mime):
    def respond(request, timeout):
        assert timeout == 20
        assert request.full_url == "https://vision.example/v1/chat/completions"
        assert request.get_header("Authorization") == "Bearer secret-test-key"
        payload = json.loads(request.data)
        assert payload["model"] == "qwen3-vl-plus"
        assert payload["max_tokens"] == 300
        visual, prompt = payload["messages"][0]["content"]
        assert prompt["text"] == service.MEDIA_PROMPT
        assert visual[f"{kind}_url"] == {"url": f"data:{mime};base64,Zml4dHVyZQ=="}
        if kind == "video":
            assert visual["fps"] == 0.5
            assert "fps" not in visual["video_url"]
        else:
            assert "fps" not in visual
        return io.BytesIO(
            json.dumps(
                {"choices": [{"message": {"content": "  可见沙发。  "}}]}
            ).encode()
        )

    monkeypatch.setattr(service, "urlopen", respond)
    result = service.analyze_media(b"fixture", mime, kind)
    assert result.analysis_status == "completed"
    assert result.analysis == "可见沙发。"
    assert result.analysis_error_code is None


@pytest.mark.parametrize(
    "http_status,upstream_code,expected",
    [
        (404, "model_not_found", "model_unavailable"),
        (401, "invalid_api_key", "authentication_failed"),
        (403, "private-provider-details", "authentication_failed"),
        (429, "rate_limit_exceeded", "rate_limited"),
        (408, None, "timeout"),
        (504, None, "timeout"),
        (500, "private-provider-details", "provider_unavailable"),
        (404, None, "provider_unavailable"),
    ],
)
def test_upstream_errors_are_actionable_and_logs_exclude_secrets(
    monkeypatch, caplog, http_status, upstream_code, expected
):
    def fail(*args, **kwargs):
        raise HTTPError(
            "https://vision.example/v1?secret=query-token",
            http_status,
            "private-exception-details",
            {},
            io.BytesIO(
                json.dumps(
                    {
                        "error": {
                            "code": upstream_code,
                            "message": "secret-test-key data:image/png;base64,private-media",
                        }
                    }
                ).encode()
            ),
        )

    monkeypatch.setattr(service, "urlopen", fail)
    result = service.analyze_media(b"fixture", "image/png", "image")
    assert result.analysis is None and result.analysis_status == "failed"
    assert result.analysis_error_code == expected
    record = json.loads(caplog.records[-1].message.removeprefix("media_analysis "))
    assert record["http_status"] == http_status
    assert record["model"] == "qwen3-vl-plus"
    assert record["error_code"] == expected
    assert record["duration_ms"] >= 0
    for forbidden in (
        "private-",
        "secret-test-key",
        "query-token",
        "https://",
        "base64",
    ):
        assert forbidden not in caplog.text
        assert forbidden not in result.model_dump_json()


@pytest.mark.parametrize(
    "body", [b"not json", b"null", b"[]", b'{"error":[]}', b"x" * 5000]
)
def test_malformed_error_body_keeps_status_and_no_raw_details(
    monkeypatch, caplog, body
):
    def fail(*args, **kwargs):
        raise HTTPError(
            "https://vision.example", 503, "unavailable", {}, io.BytesIO(body)
        )

    monkeypatch.setattr(service, "urlopen", fail)
    result = service.analyze_media(b"fixture", "image/png", "image")
    assert result.analysis_error_code == "provider_unavailable"
    assert '"http_status": 503' in caplog.text


@pytest.mark.parametrize(
    "error,expected",
    [
        (TimeoutError("secret-test-key"), "timeout"),
        (URLError(TimeoutError("private-timeout")), "timeout"),
        (URLError("private-network-details"), "provider_unavailable"),
        (ConnectionResetError("private-network-details"), "provider_unavailable"),
    ],
)
def test_network_failures_make_one_bounded_attempt(
    monkeypatch, caplog, error, expected
):
    calls = []

    def fail(*args, **kwargs):
        calls.append(1)
        raise error

    monkeypatch.setattr(service, "urlopen", fail)
    result = service.analyze_media(b"fixture", "image/png", "image")
    assert result.analysis_error_code == expected and calls == [1]
    assert "private-" not in caplog.text and "secret-test-key" not in caplog.text


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"null",
        b"[]",
        b"{}",
        b'{"choices":[]}',
        *[
            json.dumps({"choices": [{"message": {"content": content}}]}).encode()
            for content in (None, "", " \n ", [], {}, 123, "x" * 4001)
        ],
        b"x" * 65537,
    ],
)
def test_empty_or_malformed_success_cannot_be_completed(monkeypatch, body):
    monkeypatch.setattr(service, "urlopen", lambda *args, **kwargs: io.BytesIO(body))
    result = service.analyze_media(b"fixture", "image/png", "image")
    assert result.analysis is None and result.analysis_status == "failed"
    assert result.analysis_error_code == "invalid_response"


@pytest.mark.parametrize("reason", ["oversized", "key", "endpoint", "model"])
def test_local_unavailability_does_not_call_provider(monkeypatch, reason):
    def unexpected(*args, **kwargs):
        pytest.fail("provider must not be called")

    monkeypatch.setattr(service, "urlopen", unexpected)
    if reason == "key":
        monkeypatch.delenv("VISION_TEST_KEY")
    elif reason == "endpoint":
        monkeypatch.setattr(settings, "LLM_API_BASE_URL", "")
    elif reason == "model":
        monkeypatch.setattr(settings, "LLM_VISION_MODEL", " ")
    result = service.analyze_media(
        b"x" * (101 if reason == "oversized" else 1), "image/png", "image"
    )
    assert result.analysis_status == (
        "skipped_too_large" if reason == "oversized" else "unavailable"
    )
    assert result.analysis is None

"""Bounded visual observations; failure never pretends an upload failed."""

import base64
import json
import logging
import os
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from api.config import settings
from api.domain.media import MediaAnalysisErrorCode, MediaAnalysisResult

logger = logging.getLogger(__name__)
MEDIA_PROMPT = """你正在核对用户上传的新加坡出租房源媒体。只描述画面中可直接观察到的事实，例如房间类型、家具、采光、装修、设施和明显状况；视频可概括不同镜头。不要猜测地址、价格、面积、楼层或画面外设施，也不要做人脸识别。用简洁中文输出，若无法辨认请明确说明。"""
# Only these provider codes can enter logs. Never log arbitrary upstream strings.
PROVIDER_CODES = {
    "model_not_found",
    "invalid_api_key",
    "InvalidApiKey",
    "rate_limit_exceeded",
    "Throttling",
}


def analyze_media(
    content: bytes, content_type: str, media_type: str
) -> MediaAnalysisResult:
    started = time.monotonic()

    def failure(
        code: MediaAnalysisErrorCode,
        http_status: int | None = None,
        provider_code: str | None = None,
    ) -> MediaAnalysisResult:
        # Exclude the API key, URLs, filenames, request/response bodies and media.
        logger.warning(
            "media_analysis %s",
            json.dumps(
                {
                    "model": re.sub(
                        r"[^A-Za-z0-9_.:-]", "_", settings.LLM_VISION_MODEL
                    )[:120],
                    "media_type": media_type
                    if media_type in {"image", "video"}
                    else "unknown",
                    "error_code": code,
                    "http_status": http_status,
                    "provider_code": provider_code,
                    "duration_ms": round((time.monotonic() - started) * 1000),
                }
            ),
        )
        return MediaAnalysisResult(
            analysis_status="unavailable" if code == "not_configured" else "failed",
            analysis_error_code=code,
        )

    if len(content) > settings.MEDIA_ANALYSIS_MAX_BYTES:
        return MediaAnalysisResult(analysis_status="skipped_too_large")
    key_name = settings.LLM_API_KEY_ENV.strip()
    api_key = (
        (getattr(settings, key_name, "") or os.getenv(key_name)) if key_name else ""
    )
    from api.llm.model_policy import model_allowed

    if (
        not model_allowed(settings.LLM_VISION_MODEL)
        or not api_key
        or not settings.LLM_API_BASE_URL
        or not settings.LLM_VISION_MODEL.strip()
    ):
        return failure("not_configured")
    data_url = f"data:{content_type};base64,{base64.b64encode(content).decode('ascii')}"
    visual = (
        {"type": "image_url", "image_url": {"url": data_url}}
        if media_type == "image"
        else {"type": "video_url", "video_url": {"url": data_url}, "fps": 0.5}
    )
    payload = {
        "model": settings.LLM_VISION_MODEL,
        "messages": [
            {
                "role": "user",
                "content": [visual, {"type": "text", "text": MEDIA_PROMPT}],
            }
        ],
        "temperature": 0.1,
        "max_tokens": 300,
    }
    try:
        request = Request(
            f"{settings.LLM_API_BASE_URL.rstrip('/')}/chat/completions",
            data=json.dumps(payload).encode(),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urlopen(request, timeout=settings.LLM_TIMEOUT_SECONDS) as response:
            raw = response.read(65537)
        if len(raw) > 65536:
            return failure("invalid_response")
        result = json.loads(raw)["choices"][0]["message"]["content"]
        if (
            not isinstance(result, str)
            or not result.strip()
            or len(result.strip()) > 4000
        ):
            return failure("invalid_response")
        return MediaAnalysisResult(analysis=result.strip(), analysis_status="completed")
    except HTTPError as exc:
        provider_code = None
        try:
            with exc:
                upstream = json.loads(exc.read(4096))
            candidate = upstream.get("error", {}).get("code")
            if isinstance(candidate, str) and candidate in PROVIDER_CODES:
                provider_code = candidate
        except (ValueError, AttributeError, OSError):
            pass
        code: MediaAnalysisErrorCode = "provider_unavailable"
        if exc.code in {401, 403}:
            code = "authentication_failed"
        elif exc.code == 429:
            code = "rate_limited"
        elif exc.code in {408, 504}:
            code = "timeout"
        elif provider_code == "model_not_found":
            code = "model_unavailable"
        return failure(code, exc.code, provider_code)
    except (TimeoutError, URLError, OSError) as exc:
        timed_out = isinstance(exc, TimeoutError) or (
            isinstance(exc, URLError) and isinstance(exc.reason, TimeoutError)
        )
        return failure("timeout" if timed_out else "provider_unavailable")
    except (KeyError, IndexError, TypeError, ValueError):
        return failure("invalid_response")

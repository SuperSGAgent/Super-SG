from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest
from urllib.request import urlopen

from api.config import settings

ALLOWED_AUDIO_TYPES = {
    "audio/flac": "flac",
    "audio/m4a": "m4a",
    "audio/mp4": "mp4",
    "audio/mpeg": "mp3",
    "audio/ogg": "ogg",
    "audio/wav": "wav",
    "audio/webm": "webm",
    "audio/x-m4a": "m4a",
}


class SpeechTranscriptionError(Exception):
    """A bounded speech transcription failure safe for route-level mapping."""


class InvalidAudioError(SpeechTranscriptionError):
    pass


class SpeechProviderUnavailableError(SpeechTranscriptionError):
    pass


@dataclass(frozen=True)
class SpeechTranscript:
    text: str
    model: str


def transcribe_audio(content: bytes, content_type: str) -> SpeechTranscript:
    normalized_type = content_type.split(";", 1)[0].strip().lower()
    if normalized_type not in ALLOWED_AUDIO_TYPES:
        raise InvalidAudioError("unsupported audio type")
    if not content:
        raise InvalidAudioError("empty audio")
    if len(content) > settings.SPEECH_MAX_BYTES:
        raise InvalidAudioError("audio exceeds size limit")

    key_name = settings.SPEECH_API_KEY_ENV.strip() or settings.LLM_API_KEY_ENV.strip()
    api_key = (
        (getattr(settings, key_name, "") or os.getenv(key_name)) if key_name else ""
    )
    api_base_url = settings.SPEECH_API_BASE_URL or settings.LLM_API_BASE_URL
    from api.llm.model_policy import model_allowed

    if not api_key or not api_base_url or not settings.SPEECH_MODEL.strip() or not model_allowed(settings.SPEECH_MODEL):
        raise SpeechProviderUnavailableError("speech provider is not configured")

    data_url = (
        f"data:{normalized_type};base64,{base64.b64encode(content).decode('ascii')}"
    )
    payload = {
        "model": settings.SPEECH_MODEL,
        "messages": [
            {
                "role": "user",
                "content": [{"type": "input_audio", "input_audio": {"data": data_url}}],
            }
        ],
        "stream": False,
        "asr_options": {"enable_itn": True},
    }
    request = UrlRequest(
        f"{api_base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=settings.SPEECH_TIMEOUT_SECONDS) as response:
            body = json.load(response)
        text = str(body["choices"][0]["message"]["content"]).strip()
    except (
        HTTPError,
        URLError,
        TimeoutError,
        KeyError,
        TypeError,
        ValueError,
        json.JSONDecodeError,
    ) as exc:
        raise SpeechProviderUnavailableError("speech provider request failed") from exc
    if not text:
        raise InvalidAudioError("no speech detected")
    return SpeechTranscript(text=text, model=settings.SPEECH_MODEL)

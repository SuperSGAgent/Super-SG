import io
import json

import pytest

from api.services import speech


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


def test_transcribe_audio_sends_multipart_and_returns_trimmed_text(monkeypatch):
    monkeypatch.setattr(speech.settings, "SPEECH_MODEL", "fixture-asr")
    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return FakeResponse(
            json.dumps(
                {"choices": [{"message": {"content": "  NUS 附近找房  "}}]}
            ).encode()
        )

    monkeypatch.setattr(speech.settings, "SPEECH_API_KEY_ENV", "DASHSCOPE_API_KEY")
    monkeypatch.setattr(speech.settings, "DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(
        speech.settings, "SPEECH_API_BASE_URL", "https://speech.example/v1"
    )
    monkeypatch.setattr(speech, "urlopen", fake_urlopen)

    result = speech.transcribe_audio(b"audio-content", "audio/webm;codecs=opus")

    assert result.text == "NUS 附近找房"
    assert result.model == speech.settings.SPEECH_MODEL
    assert captured["request"].full_url.endswith("/chat/completions")
    assert captured["request"].headers["Authorization"] == "Bearer test-key"
    payload = json.loads(captured["request"].data)
    assert payload["model"] == speech.settings.SPEECH_MODEL
    audio = payload["messages"][0]["content"][0]["input_audio"]["data"]
    assert audio.startswith("data:audio/webm;base64,")


@pytest.mark.parametrize(
    "content,content_type", [(b"", "audio/webm"), (b"x", "text/plain")]
)
def test_transcribe_audio_rejects_invalid_input(content, content_type):
    with pytest.raises(speech.InvalidAudioError):
        speech.transcribe_audio(content, content_type)


def test_transcribe_audio_rejects_oversize_input(monkeypatch):
    monkeypatch.setattr(speech.settings, "SPEECH_MAX_BYTES", 2)

    with pytest.raises(speech.InvalidAudioError):
        speech.transcribe_audio(b"abc", "audio/webm")


def test_transcribe_audio_requires_provider_configuration(monkeypatch):
    monkeypatch.setattr(speech.settings, "SPEECH_API_KEY_ENV", "DASHSCOPE_API_KEY")
    monkeypatch.setattr(speech.settings, "DASHSCOPE_API_KEY", "")
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)

    with pytest.raises(speech.SpeechProviderUnavailableError):
        speech.transcribe_audio(b"audio", "audio/webm")

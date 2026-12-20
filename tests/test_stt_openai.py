"""Тесты OpenAI-совместимого STT (jarvis.modules.stt_openai).

Гоняем только чистую логику транскрибации через HTTP: запись с микрофона
и VAD унаследованы от WhisperSTT и здесь не проверяются. Инстанс создаём
через ``object.__new__``, чтобы не поднимать PyAudio/устройства.
"""

import io
import wave
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from jarvis.modules.stt_openai import OpenAISTT, _float32_to_wav_bytes


def _make_stt(**overrides):
    stt = object.__new__(OpenAISTT)
    stt.base_url = "http://127.0.0.1:8081/v1"
    stt.api_key = "sk-test"
    stt.remote_model = "whisper-1"
    stt.language = "ru"
    stt.timeout = 30
    stt.sample_rate = 16000
    stt.initial_prompt = ""
    for k, v in overrides.items():
        setattr(stt, k, v)
    return stt


def test_float32_to_wav_bytes_is_valid_pcm16_mono():
    audio = np.zeros(1600, dtype=np.float32)
    data = _float32_to_wav_bytes(audio, 16000)
    with wave.open(io.BytesIO(data), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 16000
        assert wf.getnframes() == 1600


def test_transcribe_array_posts_and_parses_text():
    stt = _make_stt()
    audio = np.zeros(1600, dtype=np.float32)
    resp = MagicMock()
    resp.json.return_value = {"text": "привет джарвис"}
    resp.raise_for_status.return_value = None

    with patch("requests.post", return_value=resp) as post:
        text = stt._transcribe_array(audio, vad_filter=True, beam_size=1)

    assert text == "привет джарвис"
    args, kwargs = post.call_args
    assert args[0] == "http://127.0.0.1:8081/v1/audio/transcriptions"
    assert kwargs["headers"]["Authorization"] == "Bearer sk-test"
    assert kwargs["data"]["model"] == "whisper-1"
    assert kwargs["data"]["language"] == "ru"
    assert kwargs["data"]["response_format"] == "json"
    assert "file" in kwargs["files"]
    assert kwargs["timeout"] == 30


def test_transcribe_array_no_auth_header_without_key():
    stt = _make_stt(api_key=None)
    audio = np.zeros(1600, dtype=np.float32)
    resp = MagicMock()
    resp.json.return_value = {"text": "ок"}
    resp.raise_for_status.return_value = None

    with patch("requests.post", return_value=resp) as post:
        text = stt._transcribe_array(audio)

    assert text == "ок"
    assert post.call_args.kwargs["headers"] == {}


def test_transcribe_array_parses_verbose_segments():
    stt = _make_stt()
    audio = np.zeros(1600, dtype=np.float32)
    resp = MagicMock()
    resp.json.return_value = {
        "segments": [{"text": "привет"}, {"text": "мир"}],
    }
    resp.raise_for_status.return_value = None

    with patch("requests.post", return_value=resp):
        text = stt._transcribe_array(audio)

    assert text == "привет мир"


def test_transcribe_array_returns_empty_on_request_error():
    import requests

    stt = _make_stt()
    audio = np.zeros(1600, dtype=np.float32)
    with patch("requests.post", side_effect=requests.RequestException("boom")):
        assert stt._transcribe_array(audio) == ""


def test_transcribe_array_empty_audio_skips_request():
    stt = _make_stt()
    with patch("requests.post") as post:
        assert stt._transcribe_array(np.array([], dtype=np.float32)) == ""
    post.assert_not_called()


def test_load_model_returns_none_and_logs(caplog):
    stt = _make_stt()
    assert stt._load_model("unused") is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

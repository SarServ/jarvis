#!/usr/bin/env python3
"""Speech-to-Text через OpenAI-совместимый HTTP API (``/audio/transcriptions``).

Позволяет вынести распознавание речи на внешний сервер (whisper.cpp server,
faster-whisper-server, LM Studio, vLLM, OpenAI и т.п.) вместо загрузки
локальных весов. Наследует запись с микрофона + VAD у
:class:`WhisperSTT` и переопределяет только транскрибацию и загрузку
модели (локальные веса не грузятся).
"""

import io
import logging
import wave
from typing import Any, Optional

import numpy as np

from .stt_whisper import WhisperSTT

logger = logging.getLogger(__name__)


def _float32_to_wav_bytes(audio: np.ndarray, sample_rate: int) -> bytes:
    """Собирает 16-bit PCM mono WAV из float32-массива [-1.0, 1.0]."""
    clipped = np.clip(audio, -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


class OpenAISTT(WhisperSTT):
    """STT через OpenAI-совместимый сервер (HTTP)."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8081/v1",
        api_key: Optional[str] = None,
        model: str = "whisper-1",
        language: str = "ru",
        timeout: int = 60,
        partial_interval_ms: int = 1000,
        **kwargs: Any,
    ):
        self.base_url = (base_url or "").rstrip("/")
        self.api_key = api_key or None
        self.remote_model = model
        self.language = language
        self.timeout = timeout
        # Локальные веса не грузим: _load_model переопределён ниже.
        super().__init__(
            partial_interval_ms=partial_interval_ms,
            **kwargs,
        )

    def _load_model(self, model_source: str) -> Any:
        """Ничего не грузит — распознавание выполняет удалённый сервер."""
        logger.info(
            f"🌐 OpenAI-совместимый STT: {self.base_url} (model={self.remote_model})"
        )
        return None

    def _transcribe_array(
        self,
        audio: np.ndarray,
        vad_filter: bool = False,
        beam_size: int = 3,
        initial_prompt: Optional[str] = None,
    ) -> str:
        """Отправляет аудио на ``{base_url}/audio/transcriptions``.

        Аргументы ``vad_filter``/``beam_size``/``initial_prompt`` совместимы
        с сигнатурой родителя; серверные параметры VAD/beam игнорируются.
        """
        if audio is None or len(audio) == 0:
            return ""

        import requests

        url = f"{self.base_url}/audio/transcriptions"
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        wav_bytes = _float32_to_wav_bytes(audio, self.sample_rate)
        files = {"file": ("audio.wav", wav_bytes, "audio/wav")}
        data: dict[str, str] = {
            "model": self.remote_model,
            "response_format": "json",
        }
        if self.language:
            data["language"] = self.language
        prompt = initial_prompt if initial_prompt is not None else self.initial_prompt
        if prompt:
            data["prompt"] = prompt

        try:
            r = requests.post(
                url,
                headers=headers,
                files=files,
                data=data,
                timeout=self.timeout,
            )
            r.raise_for_status()
            payload = r.json()
        except requests.RequestException as e:
            logger.error(f"❌ Ошибка OpenAI STT ({url}): {e}")
            return ""
        except ValueError as e:
            logger.error(f"❌ Некорректный ответ OpenAI STT: {e}")
            return ""

        if not isinstance(payload, dict):
            return ""
        text = payload.get("text")
        if not text:
            # Некоторые серверы при verbose_json отдают segments.
            segments = payload.get("segments") or []
            text = " ".join(
                seg.get("text", "").strip() for seg in segments if isinstance(seg, dict)
            )
        return (text or "").strip()

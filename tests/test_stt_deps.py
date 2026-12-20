"""Tests that optional STT deps give friendly import/runtime errors."""

from __future__ import annotations

import pytest


class TestOptionalSTTDeps:
    def test_whisper_stt_raises_friendly_error_when_pyaudio_missing(self, monkeypatch):
        import jarvis.modules.stt_whisper as whisper_mod

        monkeypatch.setattr(whisper_mod, "pyaudio", None)

        with pytest.raises(RuntimeError) as exc_info:
            whisper_mod.WhisperSTT(model_size="tiny")
        assert "PyAudio is not installed" in str(exc_info.value)

    def test_openai_stt_import_succeeds(self):
        from jarvis.modules.stt_openai import OpenAISTT

        assert OpenAISTT is not None

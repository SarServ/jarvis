"""P18: unit tests для audio-pipeline модулей (stt, stt_whisper, tts, vad, dictation).

Эти модули в production'е тащат за собой torch / faster-whisper /
silero-vad / pyaudio — гигабайты весов и нативные библиотеки. Тесты
здесь работают через monkeypatch'ить heavy deps в sys.modules до import'а
тестируемого модуля. Реальные модели не скачиваются, реальный микрофон
не открывается.

Покрытие фокусное (3-5 тестов на модуль), а не «100% line coverage».
"""

import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch


# ──────────────────────────────────────────────────────────
# Стабы для тяжёлых зависимостей. Должны лежать в sys.modules
# ДО того как pytest импортирует тестируемые модули — мы добавляем
# их на уровне модуля.
# ──────────────────────────────────────────────────────────


def _ensure_stub(name: str, attrs: dict | None = None):
    """Регистрирует фейковый модуль только если оригинал vraiment
    недоступен для импорта. Если настоящий пакет установлен — пусть
    импортируется, чтобы patch('torch.hub.load') etc. находили реальные
    пути (но мы всё равно их мокаем в самих тестах).
    """
    if name in sys.modules:
        return
    import importlib.util

    if importlib.util.find_spec(name) is not None:
        return
    mod = types.ModuleType(name)
    if attrs:
        for k, v in attrs.items():
            setattr(mod, k, v)
    sys.modules[name] = mod


# faster_whisper
_ensure_stub("faster_whisper", {"WhisperModel": MagicMock()})
# silero_vad (используется как `silero_vad` через torch.hub.load в реальности —
# но если кто-то импортит модуль напрямую, у него должен быть)
_ensure_stub("silero_vad")
try:
    import silero_vad  # noqa: F401
except Exception:
    # Пакет установлен, но не импортируем (torchaudio/_extension не грузится
    # на cp314 + torch 2.13) — юнит-тесты обёртки мокают его функции.
    _silero_stub = types.ModuleType("silero_vad")
    for _name in (
        "load_silero_vad",
        "VADIterator",
        "get_speech_timestamps",
        "collect_chunks",
        "save_audio",
        "read_audio",
    ):
        setattr(_silero_stub, _name, MagicMock())
    sys.modules["silero_vad"] = _silero_stub
# torch — тащится через vad.py → stt_whisper.py
_ensure_stub("torch")
# audioop — удалён из stdlib на Python 3.13+; стаб на случай его отсутствия
_ensure_stub("audioop")


# ──────────────────────────────────────────────────────────
# VAD
# ──────────────────────────────────────────────────────────


class TestVAD:
    def _make_vad(self):
        # Мокаем ОБА источника: pip-пакет silero_vad и torch.hub fallback.
        with (
            patch("silero_vad.load_silero_vad", return_value=MagicMock()),
            patch("torch.hub.load") as mock_load,
        ):
            mock_load.return_value = (
                MagicMock(),  # model
                (MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()),
            )
            from jarvis.modules.vad import SileroVAD

            return SileroVAD(threshold=0.5, sampling_rate=16000)

    def test_vad_initializes_with_default_params(self):
        vad = self._make_vad()
        assert vad.threshold == 0.5
        assert vad.sampling_rate == 16000

    def test_vad_stores_speech_durations(self):
        vad = self._make_vad()
        assert vad.min_speech_duration_ms == 250
        assert vad.min_silence_duration_ms == 500

    def test_vad_iterator_wrapper_imports(self):
        # VADIteratorWrapper должен импортироваться без поднятия модели
        with patch("torch.hub.load") as mock_load:
            mock_load.return_value = (MagicMock(), (MagicMock(),) * 5)
            from jarvis.modules.vad import VADIteratorWrapper

            assert VADIteratorWrapper is not None


# ──────────────────────────────────────────────────────────
# Whisper STT
# ──────────────────────────────────────────────────────────


class TestWhisperSTT:
    def test_whisper_instantiates_with_mocked_model(self):
        with (
            patch("faster_whisper.WhisperModel") as mock_wm,
            patch("jarvis.modules.stt_whisper.pyaudio.PyAudio") as mock_pa,
        ):
            mock_wm.return_value = MagicMock()
            mock_pa.return_value = MagicMock()
            from jarvis.modules.stt_whisper import WhisperSTT

            stt = WhisperSTT(
                model_size="tiny",
                sample_rate=16000,
                device_name=None,
                use_vad=False,
            )
            assert stt is not None

    def test_whisper_has_recognize_method(self):
        with (
            patch("faster_whisper.WhisperModel") as mock_wm,
            patch("jarvis.modules.stt_whisper.pyaudio.PyAudio"),
        ):
            mock_wm.return_value = MagicMock()
            from jarvis.modules.stt_whisper import WhisperSTT

            stt = WhisperSTT(
                model_size="tiny", sample_rate=16000, device_name=None, use_vad=False
            )
            assert hasattr(stt, "recognize_from_mic")

    def test_whisper_recognize_from_mic_cleans_up_on_stop_stream_error(self):
        with (
            patch("faster_whisper.WhisperModel") as mock_wm,
            patch("jarvis.modules.stt_whisper.pyaudio.PyAudio"),
        ):
            mock_wm.return_value = MagicMock()
            from jarvis.modules.stt_whisper import WhisperSTT

            stt = WhisperSTT(
                model_size="tiny", sample_rate=16000, device_name=None, use_vad=False
            )
            mock_stream = MagicMock()
            mock_stream.is_active.return_value = False
            mock_stream.stop_stream.side_effect = RuntimeError("whisper stop failed")
            stt.audio.open.return_value = mock_stream
            stt.vad_iterator = MagicMock()

            stt.recognize_from_mic(phrase_time_limit=1)

            mock_stream.close.assert_called_once()
            stt.vad_iterator.reset.assert_called_once()


# ──────────────────────────────────────────────────────────
# TTS
# ──────────────────────────────────────────────────────────


class TestGTTSTempFile:
    """P17: temp-файл удаляется даже при exception в gTTS.save."""

    def test_temp_file_cleaned_on_exception(self, monkeypatch, tmp_path):
        from jarvis.modules import tts

        # Перенаправляем /tmp/jarvis на tmp_path (сохранено для leak-проверок)

        class FakeGTTS:
            def __init__(self, *a, **kw):
                pass

            def save(self, p):
                raise RuntimeError("simulated gTTS failure")

        # Конструируем GTTSFallback в обход __init__ чтобы не зависеть
        # от реального gtts
        gtts_inst = tts.GTTSFallback.__new__(tts.GTTSFallback)
        gtts_inst.gTTS = FakeGTTS
        gtts_inst.lang = "ru"
        gtts_inst.slow = False

        # Подменяем /tmp/jarvis на наш tmp_path
        monkeypatch.setattr("jarvis.modules.tts.Path", Path)
        # Чтобы код использовал tmp_path вместо /tmp/jarvis, патчим mkdir/tempfile.
        # Простой путь: запускаем как есть, потом проверяем что в /tmp/jarvis
        # не появилось файлов от нашего вызова (через tracking всех существующих
        # файлов до и после).
        before = (
            set(Path("/tmp/jarvis").glob("*.mp3"))
            if Path("/tmp/jarvis").exists()
            else set()
        )
        gtts_inst.speak("test", play=False)
        after = (
            set(Path("/tmp/jarvis").glob("*.mp3"))
            if Path("/tmp/jarvis").exists()
            else set()
        )
        leaked = after - before
        assert not leaked, f"Leaked temp files on exception: {leaked}"

    def test_temp_file_cleaned_when_play_false(self, monkeypatch):
        """play=False должен всё равно вычистить temp-файл."""
        from jarvis.modules import tts

        class FakeGTTS:
            def __init__(self, *a, **kw):
                pass

            def save(self, p):
                Path(p).touch()

        gtts_inst = tts.GTTSFallback.__new__(tts.GTTSFallback)
        gtts_inst.gTTS = FakeGTTS
        gtts_inst.lang = "ru"
        gtts_inst.slow = False

        before = (
            set(Path("/tmp/jarvis").glob("*.mp3"))
            if Path("/tmp/jarvis").exists()
            else set()
        )
        result = gtts_inst.speak("test", play=False)
        after = (
            set(Path("/tmp/jarvis").glob("*.mp3"))
            if Path("/tmp/jarvis").exists()
            else set()
        )
        leaked = after - before
        assert result is True
        assert not leaked, f"Leaked when play=False: {leaked}"


class TestTTSWorkerLock:
    def test_worker_has_lock_and_safe_idle(self):
        import threading
        from jarvis.modules.tts import TTSWorker

        w = TTSWorker(None)
        assert hasattr(w, "_lock")
        assert isinstance(w._lock, type(threading.Lock()))
        assert w.wait_idle(timeout=1) is True
        w.close(timeout=1)


# ──────────────────────────────────────────────────────────
# Dictation
# ──────────────────────────────────────────────────────────


class TestDictation:
    def test_type_text_uses_ydotool_on_wayland(self, monkeypatch):
        from jarvis.modules import dictation

        calls = []

        def fake_run(args, **kw):
            calls.append(args)

            class R:
                returncode = 0

            return R()

        monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
        monkeypatch.setattr(
            dictation.shutil,
            "which",
            lambda n: f"/usr/bin/{n}" if n == "ydotool" else None,
        )
        monkeypatch.setattr(dictation, "_ensure_ydotoold", lambda *a, **k: True)
        monkeypatch.setattr(dictation.subprocess, "run", fake_run)
        dictation._type_text("hello")
        assert calls, "subprocess.run was not called"
        assert calls[0][0] == "ydotool"

    def test_type_text_uses_xdotool_on_x11(self, monkeypatch):
        from jarvis.modules import dictation

        calls = []

        def fake_run(args, **kw):
            calls.append(args)

            class R:
                returncode = 0

            return R()

        monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
        monkeypatch.setattr(
            dictation.shutil,
            "which",
            lambda n: f"/usr/bin/{n}" if n == "xdotool" else None,
        )
        monkeypatch.setattr(dictation, "_ensure_ydotoold", lambda *a, **k: False)
        monkeypatch.setattr(dictation.subprocess, "run", fake_run)
        dictation._type_text("hello")
        assert calls
        assert calls[0][0] == "xdotool"
        assert calls[0][1] == "type"

    def test_type_text_skips_empty(self, monkeypatch):
        from jarvis.modules import dictation

        calls = []

        def fake_run(*a, **kw):
            calls.append(a)

        monkeypatch.setattr(dictation.subprocess, "run", fake_run)
        dictation._type_text("")
        dictation._type_text("   ")
        assert not calls, "Should not invoke subprocess for empty/whitespace text"


# ──────────────────────────────────────────────────────────
# STT base (общая обвязка микрофона)
# ──────────────────────────────────────────────────────────


class _DummySTT:
    """BaseSTT без PyAudio: audio подсовывается снаружи."""

    def __new__(cls, audio, sample_rate=16000, device_name=None):
        from jarvis.modules.stt_base import BaseSTT

        class _Impl(BaseSTT):
            def __init__(self, audio, sample_rate, device_name):
                self.sample_rate = sample_rate
                self.device_name = device_name
                self.audio = audio
                self.device_index = self._find_device()
                self.mic_sample_rate = self._get_device_sample_rate()
                self.mic_channels = self._get_device_channels()

        return _Impl(audio, sample_rate, device_name)


def _audio_mock(devices, default=None):
    audio = MagicMock()
    default = default or {
        "name": "Default Mic",
        "defaultSampleRate": 44100,
        "maxInputChannels": 1,
    }
    audio.get_default_input_device_info.return_value = default
    audio.get_device_count.return_value = len(devices)
    audio.get_device_info_by_index.side_effect = lambda i: devices[i]
    return audio


class TestSTTBase:
    def test_find_device_by_name(self):
        devices = [
            {"name": "HDA Intel", "maxInputChannels": 2, "defaultSampleRate": 44100},
            {"name": "Fifine K669", "maxInputChannels": 1, "defaultSampleRate": 48000},
        ]
        stt = _DummySTT(_audio_mock(devices), device_name="fifine")
        assert stt.device_index == 1
        assert stt.mic_sample_rate == 48000
        assert stt.mic_channels == 1

    def test_missing_device_falls_back_to_default(self):
        devices = [
            {"name": "HDA Intel", "maxInputChannels": 2, "defaultSampleRate": 44100},
        ]
        stt = _DummySTT(_audio_mock(devices), device_name="несуществующий")
        # Явный индекс обязателен: input_device_index=None вешает ALSA-поток.
        assert stt.device_index == 0
        assert stt.mic_sample_rate == 44100

    def test_empty_device_name_uses_explicit_default_index(self):
        default = {
            "index": 19,
            "name": "default",
            "defaultSampleRate": 44100,
            "maxInputChannels": 128,
        }
        stt = _DummySTT(_audio_mock([], default=default), device_name="")
        # Явный индекс дефолтного устройства, а не None.
        assert stt.device_index == 19

    def test_open_input_stream_falls_back_to_mono(self):
        from unittest.mock import MagicMock

        stt = _DummySTT(_audio_mock([]), device_name="")
        stt.mic_channels = 2
        stt.device_index = 19

        def fake_open(**kwargs):
            if kwargs["channels"] == 2:
                raise OSError(-9998, "Invalid number of channels")
            return MagicMock(name="stream")

        stt.audio.open.side_effect = fake_open
        stream = stt.open_input_stream()
        assert stream is not None
        assert stt.mic_channels == 1

    def test_open_input_stream_raises_when_all_fail(self):
        import pytest

        stt = _DummySTT(_audio_mock([]), device_name="")
        stt.mic_channels = 1
        stt.device_index = 19
        stt.audio.open.side_effect = OSError(-9998, "nope")
        with pytest.raises(RuntimeError):
            stt.open_input_stream()

    def test_channels_clamped_to_stereo(self):
        default = {
            "name": "Virtual 8ch",
            "defaultSampleRate": 48000,
            "maxInputChannels": 8,
        }
        stt = _DummySTT(_audio_mock([], default=default))
        assert stt.mic_channels == 2

    def test_resample_identity_when_rates_equal(self):
        import numpy as np

        from jarvis.modules.stt_base import BaseSTT

        data = np.array([100, -200, 300], dtype=np.int16).tobytes()
        out = BaseSTT._resample_pcm16(data, 16000, 16000)
        assert np.frombuffer(out, dtype=np.int16).tolist() == [100, -200, 300]

    def test_resample_48k_to_16k_halves_length(self):
        import numpy as np

        from jarvis.modules.stt_base import BaseSTT

        data = np.zeros(4800, dtype=np.int16).tobytes()
        out = BaseSTT._resample_pcm16(data, 48000, 16000)
        assert len(np.frombuffer(out, dtype=np.int16)) == 1600

    def test_resample_numpy_fallback_without_audioop(self, monkeypatch):
        import numpy as np

        import jarvis.modules.stt_base as stt_base
        from jarvis.modules.stt_base import BaseSTT

        monkeypatch.setattr(stt_base, "audioop", None)
        data = np.arange(4800, dtype=np.int16).tobytes()
        out = BaseSTT._resample_pcm16(data, 48000, 16000)
        assert isinstance(out, np.ndarray)
        assert out.dtype == np.int16
        assert len(out) == 1600
        # Identity-путь не зависит от audioop.
        same = BaseSTT._resample_pcm16(data, 16000, 16000)
        assert len(np.frombuffer(same, dtype=np.int16)) == 4800

    def test_normalize_quiet_signal_amplified(self):
        import numpy as np

        from jarvis.modules.stt_base import BaseSTT

        quiet = np.full(512, 500, dtype=np.int16)  # peak ≈ 0.015
        int16_out, float_out = BaseSTT._normalize_volume(quiet)
        peak_in = np.max(np.abs(quiet)) / 32768.0
        peak_after = float(np.max(np.abs(int16_out))) / 32768.0
        assert peak_after > peak_in * 3  # усиление до ~4x
        assert float_out.dtype == np.float32

    def test_normalize_loud_signal_untouched(self):
        import numpy as np

        from jarvis.modules.stt_base import BaseSTT

        loud = (np.sin(np.linspace(0, 50, 1024)) * 30000).astype(np.int16)
        int16_out, float_out = BaseSTT._normalize_volume(loud)
        assert np.array_equal(int16_out, loud)

    def test_list_devices_prints(self, capsys):
        devices = [
            {"name": "Mic A", "maxInputChannels": 1, "defaultSampleRate": 16000},
        ]
        stt = _DummySTT(_audio_mock(devices))
        stt.list_devices()  # унаследован от BaseSTT
        out = capsys.readouterr().out
        assert "Mic A" in out
        assert "АУДИО УСТРОЙСТВА" in out


# ──────────────────────────────────────────────────────────
# Whisper partials (промежуточные гипотезы во время записи)
# ──────────────────────────────────────────────────────────

_VAD_START = {"speech": True, "start": True, "end": False}
_VAD_MID = {"speech": True, "start": False, "end": False}
_VAD_END = {"speech": False, "start": False, "end": True}


class _ScriptedVADIterator:
    def __init__(self, script):
        self.script = list(script)
        self.i = 0

    def process_chunk(self, chunk):
        if self.i < len(self.script):
            r = self.script[self.i]
            self.i += 1
            return r
        return {"speech": False, "start": False, "end": False}

    def reset(self):
        pass


class _PumpStream:
    """Фейковый PyAudio-стрим: кормит stream_callback по чанку за вызов
    is_active(); когда чанки кончились — поток «неактивен»."""

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.cb = None

    def start_stream(self):
        pass

    def stop_stream(self):
        pass

    def close(self):
        pass

    def is_active(self):
        if self.chunks and self.cb is not None:
            # сигнатура pyaudio-callback: (in_data, frame_count, time_info, status)
            self.cb(self.chunks.pop(0), 0, None, 0)
            return True
        return False


class TestWhisperPartials:
    def _make_stt(self, **kwargs):
        with (
            patch("faster_whisper.WhisperModel") as mock_wm,
            patch("jarvis.modules.stt_whisper.pyaudio.PyAudio"),
            patch("jarvis.modules.stt_whisper.SileroVAD"),
            patch("jarvis.modules.stt_whisper.VADIteratorWrapper"),
        ):
            mock_wm.return_value = MagicMock()
            from jarvis.modules.stt_whisper import WhisperSTT

            defaults = dict(
                model_size="tiny",
                sample_rate=16000,
                device_name=None,
                use_vad=True,
            )
            defaults.update(kwargs)
            stt = WhisperSTT(**defaults)
        return stt

    def test_partial_interval_default_and_off_switch(self):
        stt = self._make_stt()
        assert stt.partial_interval_ms == 1000
        stt = self._make_stt(partial_interval_ms=0)
        assert stt.partial_interval_ms == 0
        stt = self._make_stt(partial_interval_ms=250)
        assert stt.partial_interval_ms == 250

    def test_partials_emitted_during_recording(self):
        stt = self._make_stt(partial_interval_ms=1)  # почти каждый чанк

        seg = MagicMock()
        seg.text = "привет"
        stt.model = MagicMock()
        stt.model.transcribe.return_value = ([seg], None)
        stt.vad_iterator = _ScriptedVADIterator([_VAD_START, _VAD_MID, _VAD_END])

        pump = _PumpStream([b"\x00" * 4096] * 6)

        def fake_open(**kwargs):
            pump.cb = kwargs["stream_callback"]
            return pump

        stt.audio.open.side_effect = fake_open

        partials = []
        result = stt.recognize_from_mic(phrase_time_limit=10, callback=partials.append)

        assert result == "привет"
        assert len(partials) >= 1, "partial callback не вызывался"
        assert all(t == "привет" for t in partials)

        calls = stt.model.transcribe.call_args_list
        assert len(calls) >= 2, "ожидался partial + финальный вызов transcribe"
        assert any(c.kwargs.get("vad_filter") is True for c in calls[:-1])
        assert calls[-1].kwargs.get("vad_filter") is False

    def test_partials_disabled_with_zero_interval(self):
        stt = self._make_stt(partial_interval_ms=0)

        seg = MagicMock()
        seg.text = "тест"
        stt.model = MagicMock()
        stt.model.transcribe.return_value = ([seg], None)
        stt.vad_iterator = _ScriptedVADIterator([_VAD_START, _VAD_MID, _VAD_END])

        pump = _PumpStream([b"\x00" * 4096] * 4)

        def fake_open(**kwargs):
            pump.cb = kwargs["stream_callback"]
            return pump

        stt.audio.open.side_effect = fake_open

        partials = []
        result = stt.recognize_from_mic(phrase_time_limit=10, callback=partials.append)

        assert result == "тест"
        assert partials == []
        assert stt.model.transcribe.call_count == 1  # только финальный

    def test_recognize_from_mic_vad_disabled(self):
        stt = self._make_stt(use_vad=False)
        stt.vad_iterator = None

        seg = MagicMock()
        seg.text = "распознанный текст"
        stt.model = MagicMock()
        stt.model.transcribe.return_value = ([seg], None)

        pump = _PumpStream([b"\x00" * 4096] * 4)

        def fake_open(**kwargs):
            pump.cb = kwargs["stream_callback"]
            return pump

        stt.audio.open.side_effect = fake_open

        result = stt.recognize_from_mic(phrase_time_limit=1)
        assert result == "распознанный текст"
        assert stt.model.transcribe.call_count == 1


# ──────────────────────────────────────────────────────────
# Dictation: голосовая остановка (stop_phrase_check)
# ──────────────────────────────────────────────────────────


class _FakeDictationStream:
    def __init__(self):
        self.closed = False

    def start_stream(self):
        pass

    def stop_stream(self):
        pass

    def close(self):
        self.closed = True

    def read(self, n, exception_on_overflow=False):
        return b"\x00" * (n * 2)

    def is_active(self):
        return not self.closed


class _FakeSTT:
    """STT-дубка для dictation_loop: отдаёт заготовленные фразы."""

    def __init__(self, results):
        self.results = list(results)

    def _transcribe_array(self, audio, **kwargs):
        return self.results.pop(0) if self.results else ""


class TestDictationStopPhrase:
    def _run_loop(
        self, results, script, monkeypatch, silence_timeout=0.0, **loop_kwargs
    ):
        from jarvis.modules import dictation as dict_mod

        typed = []

        def fake_type(text):
            typed.append(text)
            return True

        # Мокаем сам ввод текста: тест про диктовку, а не про бэкенд печати.
        monkeypatch.setattr(dict_mod, "_type_text", fake_type)

        with (
            patch("pyaudio.PyAudio") as mock_pa,
            patch("jarvis.modules.vad.SileroVAD"),
            patch(
                "jarvis.modules.vad.VADIteratorWrapper",
                side_effect=lambda vad: _ScriptedVADIterator(script),
            ),
        ):
            mock_pa.return_value.open.return_value = _FakeDictationStream()
            on_text = []
            result = dict_mod.dictation_loop(
                _FakeSTT(results),
                on_text=on_text.append,
                silence_timeout=silence_timeout,
                max_duration=5,
                stop_phrase_check=lambda t: (
                    t.strip().lower() in ("стоп диктовку", "закончить диктовку")
                ),
                **loop_kwargs,
            )
        return result, on_text, typed

    def test_stop_phrase_ends_dictation_and_not_typed(self, monkeypatch):
        result, on_text, typed = self._run_loop(
            ["привет мир", "стоп диктовку"],
            [_VAD_START, _VAD_MID, _VAD_END, _VAD_MID, _VAD_START, _VAD_END],
            monkeypatch,
        )
        assert result == "привет мир"
        assert on_text == ["привет мир"]
        # Стоп-фраза НЕ напечатана в окно
        assert typed == ["привет мир "]

    def test_stop_phrase_as_first_phrase_types_nothing(self, monkeypatch):
        result, on_text, typed = self._run_loop(
            ["закончить диктовку"],
            [_VAD_START, _VAD_MID, _VAD_END],
            monkeypatch,
        )
        assert result == ""
        assert on_text == []
        assert typed == []

    def test_ignore_phrases_skips_own_tts_echo(self, monkeypatch):
        """Эхо стартовой фразы JARVIS не попадает в результат и не печатается."""
        result, on_text, typed = self._run_loop(
            ["Включаю режим диктовки. Говорите текст.", "привет мир", "стоп диктовку"],
            [
                _VAD_START,
                _VAD_MID,
                _VAD_END,
                _VAD_MID,
                _VAD_START,
                _VAD_END,
                _VAD_MID,
                _VAD_START,
                _VAD_END,
                _VAD_MID,
            ],
            monkeypatch,
            ignore_phrases=["Включаю режим диктовки. Говорите текст."],
        )
        assert result == "привет мир"
        assert on_text == ["привет мир"]
        assert typed == ["привет мир "]

    def test_ignore_phrases_strips_merged_echo_prefix(self, monkeypatch):
        """STT склеил эхо и речь — в результат идёт только речь."""
        result, on_text, typed = self._run_loop(
            ["Диктовки. Говорите текст. привет мир", "стоп диктовку"],
            [
                _VAD_START,
                _VAD_MID,
                _VAD_END,
                _VAD_MID,
                _VAD_START,
                _VAD_END,
                _VAD_MID,
            ],
            monkeypatch,
            ignore_phrases=["Включаю режим диктовки. Говорите текст."],
        )
        assert result == "привет мир"
        assert on_text == ["привет мир"]
        assert typed == ["привет мир "]

    def test_idle_timeout_stops_dictation(self, monkeypatch):
        """После idle_timeout тишины диктовка завершается сама."""
        result, on_text, typed = self._run_loop(
            [],
            [_VAD_MID] * 50,
            monkeypatch,
            idle_timeout=0.05,
        )
        assert result == ""
        assert on_text == []
        assert typed == []

#!/usr/bin/env python3
"""
Общая база для STT-движков (WhisperSTT / OpenAISTT).

Сюда вынесено всё, что не зависит от конкретного движка:
поиск микрофона в PyAudio, частота/каналы устройства, список устройств,
стерео→моно, ресемплинг (audioop.ratecv) и нормализация громкости.
"""

import logging
from typing import Any, Optional, Tuple

import numpy as np

try:
    import audioop
except ModuleNotFoundError:  # Python 3.13+ без пакета audioop-lts
    audioop = None  # type: ignore[assignment]

try:
    import pyaudio
except ImportError:
    pyaudio = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

if audioop is None:
    logger.warning(
        "⚠️ Модуль audioop недоступен (удалён из stdlib на Python 3.13+). "
        "Использую numpy-ресемплинг. Установите audioop-lts или запускайте "
        "JARVIS из проекта venv: ./venv/bin/python -m jarvis run"
    )


class BaseSTT:
    """Общая обвязка микрофона для WhisperSTT и OpenAISTT."""

    def __init__(self, sample_rate: int = 16000, device_name: Optional[str] = None):
        """
        Args:
            sample_rate: Целевая частота движка (обычно 16000)
            device_name: Часть имени микрофона (None/пусто = дефолтный)
        """
        if pyaudio is None:
            raise RuntimeError(
                "PyAudio is not installed. Please install portaudio and run: pip install pyaudio"
            )

        self.sample_rate = sample_rate
        self.device_name = device_name

        # Единый экземпляр PyAudio для всех методов
        self.audio: Any = pyaudio.PyAudio()
        self._default_device_info: Optional[dict] = None
        self._device_queried: bool = False

        # Находим микрофон
        self.device_index = self._find_device()

        # Определяем частоту микрофона
        self.mic_sample_rate = self._get_device_sample_rate()

        # Определяем количество каналов (1 раз, без fallback-задержек)
        self.mic_channels = self._get_device_channels()

    # ── Устройства ───────────────────────────────────────────────

    def _get_default_input_info(self) -> Optional[dict]:
        """Возвращает информацию о дефолтном микрофоне с однократным запросом."""
        if not getattr(self, "_device_queried", False):
            self._device_queried = True
            try:
                self._default_device_info = self.audio.get_default_input_device_info()
            except Exception as e:
                logger.warning(f"⚠️ Дефолтный микрофон не определён: {e}")
                self._default_device_info = None
        return getattr(self, "_default_device_info", None)

    def _first_input_device(self) -> Optional[int]:
        """Индекс первого входного устройства (страховка, если дефолт не определён)."""
        try:
            for i in range(self.audio.get_device_count()):
                try:
                    info = self.audio.get_device_info_by_index(i)
                    if int(info.get("maxInputChannels", 0)) > 0:
                        return i
                except Exception:
                    continue
        except Exception:
            pass
        return None

    def _find_device(self) -> Optional[int]:
        """Находит микрофон по имени (использует self.audio).

        ВАЖНО: всегда возвращаем ЯВНЫЙ индекс. `input_device_index=None`
        на некоторых ALSA-системах (в т.ч. PipeWire ``default``) приводит к
        зависанию/падению при чтении из потока — распознавание тогда молча
        не получает ни одного чанка.
        """
        if not self.device_name:
            default_device = self._get_default_input_info()
            if default_device and default_device.get("index") is not None:
                index = int(default_device["index"])
                logger.info(
                    f"Используется дефолтный микрофон: {default_device['name']} (index={index})"
                )
                return index
            fallback = self._first_input_device()
            if fallback is not None:
                logger.warning(
                    f"⚠️ Дефолтный микрофон не определён, использую index={fallback}"
                )
            return fallback

        try:
            device_count = self.audio.get_device_count()
        except Exception:
            device_count = 0

        for i in range(device_count):
            try:
                info = self.audio.get_device_info_by_index(i)
                if info["maxInputChannels"] > 0:
                    if self.device_name.lower() in info["name"].lower():
                        logger.info(f"✅ Найден микрофон: {info['name']} (index={i})")
                        return i
            except Exception:
                continue

        logger.warning(
            f"⚠️ Микрофон '{self.device_name}' не найден, используется дефолтный"
        )
        default_device = self._get_default_input_info()
        if default_device and default_device.get("index") is not None:
            return int(default_device["index"])
        return self._first_input_device()

    def open_input_stream(
        self, frames_per_buffer: int = 2048, stream_callback: Any = None
    ):
        """Открывает входной поток PyAudio с fallback по числу каналов.

        Часть ALSA-устройств (например, ``default`` с ``maxInputChannels=128``)
        принимает только моно: открытие с 2 каналами падает с
        «Invalid number of channels». Пробуем заявленное число каналов, затем 1.
        """
        attempts: list[int] = []
        for ch in (self.mic_channels, 1):
            if ch not in attempts:
                attempts.append(ch)

        last_err: Optional[Exception] = None
        for ch in attempts:
            try:
                stream = self.audio.open(
                    format=pyaudio.paInt16,
                    channels=ch,
                    rate=self.mic_sample_rate,
                    input=True,
                    input_device_index=self.device_index,
                    frames_per_buffer=frames_per_buffer,
                    stream_callback=stream_callback,
                )
                if ch != self.mic_channels:
                    logger.info(
                        f"🎤 Каналы понижены до {ch} (устройство не приняло {self.mic_channels})"
                    )
                    self.mic_channels = ch
                return stream
            except Exception as e:  # noqa: BLE001 — перебираем варианты
                last_err = e
                logger.warning(f"⚠️ Не удалось открыть микрофон ({ch} кан.): {e}")

        raise RuntimeError(f"Не удалось открыть микрофон: {last_err}")

    def _get_device_sample_rate(self) -> int:
        """Получает частоту дискретизации микрофона."""
        try:
            if self.device_index is not None:
                info = self.audio.get_device_info_by_index(self.device_index)
            else:
                info = self._get_default_input_info()

            if not info:
                return self.sample_rate

            rate = int(info["defaultSampleRate"])
            logger.info(f"📊 Частота микрофона: {rate}Hz, цель: {self.sample_rate}Hz")
            return rate
        except Exception as e:
            logger.warning(
                f"⚠️ Не удалось определить частоту микрофона: {e}, fallback {self.sample_rate}Hz"
            )
            return self.sample_rate

    def _get_device_channels(self) -> int:
        """Определяет количество входных каналов микрофона (однократно)."""
        try:
            if self.device_index is not None:
                info = self.audio.get_device_info_by_index(self.device_index)
            else:
                info = self._get_default_input_info()

            if not info:
                return 1

            channels = int(info.get("maxInputChannels", 1))
            # Каналы выше 2 — виртуальные устройства; движки работают со стерео
            if channels > 2:
                channels = 2
            logger.info(f"🎤 Каналов микрофона: {channels}")
            return max(1, channels)
        except Exception as e:
            logger.warning(f"⚠️ Не удалось определить каналы микрофона: {e}, fallback 1")
            return 1

    def list_devices(self):
        """Выводит список всех аудио устройств."""
        print("\n=== АУДИО УСТРОЙСТВА ===")
        for i in range(self.audio.get_device_count()):
            info = self.audio.get_device_info_by_index(i)
            if info["maxInputChannels"] > 0:
                print(f"{i}: {info['name']}")
                print(
                    f"   Каналов: {info['maxInputChannels']}, "
                    f"Частота: {int(info['defaultSampleRate'])}Hz"
                )
        print("=" * 40)

    # ── Аудио-помощники (PCM16 mono pipeline) ────────────────────

    @staticmethod
    def _rms_level(audio_float32: Any) -> float:
        """RMS-громкость чанка для VU-метра (PR-AUDIO-REC-1).

        Возвращает 0.0–1.0 по пост-нормализованному сигналу (тому, что
        слышит движок). Пустой чанк и NaN дают 0.0 — колбэк VU-метра
        никогда не должен ронять распознавание.
        """
        try:
            if audio_float32 is None or audio_float32.size == 0:
                return 0.0
            rms = float(np.sqrt(np.mean(audio_float32.astype(np.float64) ** 2)))
            if rms != rms:  # NaN
                return 0.0
            return max(0.0, min(1.0, rms))
        except Exception:
            return 0.0

    @staticmethod
    def _stereo_to_mono(data: bytes, channels: int) -> np.ndarray:
        """PCM16-байты → int16-массив; микширует каналы в моно при >1."""
        audio_int16 = np.frombuffer(data, dtype=np.int16)
        if channels > 1:
            audio_int16 = (
                audio_int16.reshape(-1, channels).mean(axis=1).astype(np.int16)
            )
        return audio_int16

    @staticmethod
    def _resample_pcm16(data: bytes, src_rate: int, dst_rate: int) -> np.ndarray:
        """Ресемплинг PCM16 с anti-aliasing (audioop.ratecv); identity при
        равных частотах. Возвращает int16-массив.

        Если audioop недоступен (Python 3.13+ без audioop-lts), используется
        линейная интерполяция на numpy — без anti-aliasing, но без падения.
        """
        if src_rate == dst_rate:
            return np.frombuffer(data, dtype=np.int16)
        if audioop is not None:
            converted, _ = audioop.ratecv(data, 2, 1, src_rate, dst_rate, None)
            return np.frombuffer(converted, dtype=np.int16)
        samples = np.frombuffer(data, dtype=np.int16).astype(np.float32)
        if samples.size == 0:
            return np.empty(0, dtype=np.int16)
        n_out = int(round(samples.size * dst_rate / src_rate))
        if n_out <= 0:
            return np.empty(0, dtype=np.int16)
        x_src = np.arange(samples.size, dtype=np.float64)
        x_dst = np.linspace(0.0, float(samples.size - 1), n_out)
        resampled = np.interp(x_dst, x_src, samples)
        return np.clip(np.round(resampled), -32768, 32767).astype(np.int16)

    @staticmethod
    def _normalize_volume(
        audio_int16: np.ndarray,
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Нормализация громкости: подтягивает тихий голос (<0.15 peak).

        Returns:
            (int16-массив после нормализации, float32 в диапазоне [-1, 1])
        """
        audio_float32 = audio_int16.astype(np.float32) / 32768.0
        if audio_float32.size == 0:
            return audio_int16, audio_float32
        peak = float(np.max(np.abs(audio_float32)))
        if 0 < peak < 0.15:  # Только если сигнал слишком тихий
            gain = min(0.7 / peak, 4.0)  # Поднимаем до -3dB, максимум 4x
            audio_float32 = audio_float32 * gain
            audio_int16 = np.clip(
                (audio_float32 * 32768.0).astype(np.int16), -32768, 32767
            )
        return audio_int16, audio_float32

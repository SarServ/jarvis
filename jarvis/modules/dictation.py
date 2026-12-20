#!/usr/bin/env python3
"""
Модуль диктовки — голосовой ввод текста в активное окно.
VAD → запись → STT → ydotool/xdotool
"""

import os
import time
import logging
import subprocess
import numpy as np
from typing import Optional, Callable

from jarvis._env import sanitized_env

logger = logging.getLogger(__name__)


def _type_text(text: str) -> bool:
    """
    Печатает текст в активное окно.
    Wayland (KDE Plasma): ydotool
    X11: xdotool
    """
    if not text.strip():
        return True

    if os.environ.get("WAYLAND_DISPLAY"):
        # Wayland: ydotool (wtype ненадёжен на KWin-Wayland)
        try:
            res = subprocess.run(
                ["ydotool", "type", text], timeout=30, env=sanitized_env()
            )
            return res.returncode == 0
        except FileNotFoundError:
            logger.warning("⚠️ ydotool не найден. Установи: pacman -S ydotool")
            return False
        except Exception as e:
            logger.error(f"❌ ydotool: {e}")
            return False
    else:
        # X11
        try:
            res = subprocess.run(
                ["xdotool", "type", "--", text], timeout=5, env=sanitized_env()
            )
            return res.returncode == 0
        except FileNotFoundError:
            logger.warning("⚠️ xdotool не найден. Установи: pacman -S xdotool")
            return False
        except Exception as e:
            logger.error(f"❌ xdotool: {e}")
            return False


def dictation_loop(
    stt,
    on_text: Optional[Callable] = None,
    silence_timeout: float = 1.5,
    max_duration: int = 60,
    stop_phrase_check: Optional[Callable[[str], bool]] = None,
    stop_event: Optional[Callable[[], bool]] = None,
) -> str:
    """
    Цикл диктовки:
      1. Слушает микрофон (VAD буферизация)
      2. При паузе > silence_timeout → транскрибация
      3. Текст печатается в активное окно
      4. Продолжает слушать, пока не скажешь стоп-фразу
      5. Возвращает полный текст по окончании

    Args:
        stt: Экземпляр STT (WhisperSTT или OpenAISTT)
        on_text: Callback при получении текста (для вывода)
        silence_timeout: Пауза для разбивки на предложения (сек)
        max_duration: Макс. длительность диктовки (сек)
        stop_phrase_check: Проверка каждой финализированной фразы;
            True → диктовка завершается (стоп-фраза НЕ печатается и НЕ
            попадает в результат)

    Returns:
        Полный распознанный текст (без стоп-фразы)
    """
    from jarvis.modules.stt_base import BaseSTT
    from jarvis.modules.vad import SileroVAD, VADIteratorWrapper
    import pyaudio

    logger.info("🎤 Диктовка началась. Говори текст...")

    # Инициализация аудио
    audio = pyaudio.PyAudio()
    device_index = stt.device_index if hasattr(stt, "device_index") else None
    mic_rate = stt.mic_sample_rate if hasattr(stt, "mic_sample_rate") else 16000
    mic_channels = stt.mic_channels if hasattr(stt, "mic_channels") else 1

    try:
        # Открываем поток сразу с правильным числом каналов (без fallback)
        stream = audio.open(
            format=pyaudio.paInt16,
            channels=mic_channels,
            rate=mic_rate,
            input=True,
            input_device_index=device_index,
            frames_per_buffer=2048,
        )

        try:
            stream.start_stream()

            # VAD
            vad = SileroVAD(threshold=0.3, sampling_rate=16000)
            vad_iter = VADIteratorWrapper(vad)

            full_text = []
            current_segment = []
            need_resample = mic_rate != 16000
            speech_detected = False
            silence_timer = 0.0
            start_time = time.time()

            while stream.is_active():
                if stop_event is not None and stop_event():
                    logger.info("🛑 stop_event сработал — завершаю диктовку")
                    break

                if time.time() - start_time > max_duration:
                    logger.info("⏱️ Макс. время диктовки")
                    break

                data = stream.read(2048, exception_on_overflow=False)

                # Стерео → моно + ресемплинг (общие помощники STT)
                audio_int16 = BaseSTT._stereo_to_mono(data, mic_channels)
                if need_resample:
                    audio_int16 = BaseSTT._resample_pcm16(
                        audio_int16.tobytes(), mic_rate, 16000
                    )

                # VAD
                audio_float = audio_int16.astype(np.float32) / 32768.0
                vad_result = vad_iter.process_chunk(audio_float)

                if vad_result["start"]:
                    speech_detected = True
                    silence_timer = 0
                    print("\r🎤 [[говорит]]", end="", flush=True)

                if vad_result["end"]:
                    silence_timer = time.time()
                    print("\r⏳ [[жду]]", end="", flush=True)

                if speech_detected:
                    current_segment.append(audio_float)

                # Транскрибация при паузе
                if speech_detected and silence_timer > 0:
                    if time.time() - silence_timer > silence_timeout:
                        if current_segment:
                            segment = np.concatenate(current_segment)
                            current_segment = []
                            silence_timer = 0
                            speech_detected = False

                            # Транскрибация через STT-движок
                            text = _transcribe(stt, segment)

                            if text:
                                # Голосовая команда остановки — выходим,
                                # не печатая саму стоп-фразу
                                if stop_phrase_check is not None and stop_phrase_check(
                                    text
                                ):
                                    logger.info("🛑 Стоп-фраза — завершаю диктовку")
                                    break
                                full_text.append(text)
                                print(f"\r📝 {text}")
                                if on_text:
                                    on_text(text)
                                if not _type_text(text + " "):
                                    logger.warning(
                                        "⚠️ Ошибка ввода текста — завершаю диктовку"
                                    )
                                    break

                # Небольшая пауза для снижения нагрузки
                time.sleep(0.01)

        finally:
            try:
                try:
                    stream.stop_stream()
                except Exception as e:
                    logger.debug(f"stop_stream error: {e}")
            finally:
                try:
                    stream.close()
                except Exception as e:
                    logger.debug(f"stream.close error: {e}")

    finally:
        try:
            audio.terminate()
        except Exception:
            pass

    # Финальный сегмент (например, по max_duration)
    if current_segment:
        segment = np.concatenate(current_segment)
        text = _transcribe(stt, segment)
        if text and (stop_phrase_check is None or not stop_phrase_check(text)):
            full_text.append(text)
            _type_text(text + " ")

    result = " ".join(full_text)
    logger.info(f"✅ Диктовка завершена: {len(full_text)} сегментов")
    return result


def _transcribe(stt, audio: np.ndarray) -> str:
    """Транскрибация сегмента через метод самого STT-движка.

    WhisperSTT и OpenAISTT реализуют ``_transcribe_array``; любой другой
    движок для диктовки не поддерживается.
    """
    try:
        transcribe = getattr(stt, "_transcribe_array", None)
        if transcribe is None:
            logger.error(
                "❌ STT-движок не поддерживает пофрагментную транскрибацию (диктовку)"
            )
            return ""
        return (transcribe(audio) or "").strip()
    except Exception as e:
        logger.error(f"❌ Ошибка транскрибации: {e}")
        return ""

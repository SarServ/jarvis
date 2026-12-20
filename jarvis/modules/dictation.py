#!/usr/bin/env python3
"""
Модуль диктовки — голосовой ввод текста в активное окно.
VAD → запись → STT → ydotool/xdotool
"""

import difflib
import os
import re
import signal
import shutil
import time
import logging
import subprocess
from pathlib import Path
import numpy as np
from typing import Optional, Callable

from jarvis._env import sanitized_env

logger = logging.getLogger(__name__)

# Имя файла с PID активной сессии диктовки (нужно хоткею для toggle-режима)
PID_FILE_NAME = "dictation.pid"


# ── Состояние сессии (для запуска/остановки по хоткею) ───────────────────────


def _runtime_dir() -> Path:
    """Каталог для runtime-файлов сессии ($XDG_RUNTIME_DIR, иначе ~/.cache)."""
    base = os.environ.get("XDG_RUNTIME_DIR") or os.path.join(
        os.path.expanduser("~"), ".cache"
    )
    path = Path(base) / "jarvis"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _pid_file() -> Path:
    return _runtime_dir() / PID_FILE_NAME


def _pid_alive(pid: int) -> bool:
    """True, если процесс с данным PID существует."""
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True  # процесс есть, но не наш — считается живым
    except OSError:
        return False
    return True


def read_dictation_pid() -> Optional[int]:
    """PID активной сессии диктовки или None.

    Попутно удаляет протухший pid-файл, если процесс уже завершился.
    """
    pid_file = _pid_file()
    try:
        pid = int(pid_file.read_text().strip())
    except (OSError, ValueError):
        return None
    if _pid_alive(pid):
        return pid
    try:
        pid_file.unlink()
    except OSError:
        pass
    return None


def is_dictation_running() -> bool:
    """True, если где-то идёт сессия диктовки."""
    return read_dictation_pid() is not None


def stop_dictation(wait: float = 2.0) -> bool:
    """Шлёт SIGTERM активной сессии диктовки. True — если было что останавливать."""
    pid = read_dictation_pid()
    if pid is None:
        return False
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    deadline = time.time() + wait
    while time.time() < deadline:
        if not _pid_alive(pid):
            break
        time.sleep(0.1)
    return True


def _notify(title: str, message: str) -> None:
    """Показывает уведомление KDE через notify-send (best-effort)."""
    try:
        subprocess.run(["notify-send", title, message], timeout=5, env=sanitized_env())
    except Exception:
        pass


def run_dictation_session(
    stt,
    stop_phrase_check: Optional[Callable[[str], bool]] = None,
    on_text: Optional[Callable] = None,
    use_notifications: bool = True,
) -> str:
    """Обёртка над dictation_loop: pid-файл, уведомления и обработка SIGTERM.

    Нужна для запуска диктовки по глобальному хоткею: повторный вызов
    (``jarvis dictation --toggle``) шлёт SIGTERM сюда, обработчик выставляет
    флаг, и цикл завершается штатно, вернув распознанный текст.
    """
    stop_flag = {"stop": False}

    def _on_signal(signum, frame):
        stop_flag["stop"] = True

    previous = signal.signal(signal.SIGTERM, _on_signal)
    pid_file = _pid_file()
    try:
        pid_file.write_text(str(os.getpid()))
        print("🎤 Диктовка… (повторный хоткей или Ctrl+C — стоп)")
        if use_notifications:
            _notify("JARVIS", "🎤 Диктовка: слушаю…")
        try:
            return dictation_loop(
                stt,
                on_text=on_text,
                stop_phrase_check=stop_phrase_check,
                stop_event=lambda: stop_flag["stop"],
            )
        finally:
            if use_notifications:
                _notify("JARVIS", "Диктовка завершена")
    finally:
        signal.signal(signal.SIGTERM, previous)
        try:
            pid_file.unlink()
        except OSError:
            pass


def _ydotool_socket_path() -> str:
    """Путь к сокету ydotoold (совпадает с дефолтом демона)."""
    return os.environ.get("YDOTOOL_SOCKET") or os.path.join(
        os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}",
        ".ydotool_socket",
    )


def _wait_socket(path: str, timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if os.path.exists(path):
            return True
        time.sleep(0.05)
    return os.path.exists(path)


def _ensure_ydotoold(socket_path: str, wait: float = 2.0) -> bool:
    """Гарантирует, что ydotoold слушает ``socket_path``.

    Сначала пробует поднять systemd-сервис пользователя (штатный путь), при
    неудаче — запускает демон напрямую в фоне. Возвращает True, если сокет есть.
    """
    if os.path.exists(socket_path):
        return True
    if shutil.which("ydotoold") is None:
        return False

    # 1) штатный systemd-сервис пользователя (best-effort)
    if shutil.which("systemctl"):
        try:
            subprocess.run(
                ["systemctl", "--user", "start", "ydotool.service"],
                timeout=5,
                env=sanitized_env(),
                capture_output=True,
            )
        except Exception as e:  # noqa: BLE001 — сервис не обязателен
            logger.debug("systemctl --user start ydotool.service: %s", e)
        if _wait_socket(socket_path, 1.0):
            return True

    # 2) запускаем демон напрямую (detached), если сервис не помог
    try:
        subprocess.Popen(
            ["ydotoold", "--socket-path", socket_path, "--socket-perm", "0600"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            env=sanitized_env(),
        )
    except Exception as e:  # noqa: BLE001
        logger.error(f"❌ Не удалось запустить ydotoold: {e}")
        return False
    return _wait_socket(socket_path, wait)


def _paste_via_clipboard(text: str, env: dict) -> bool:
    """Вставляет текст через буфер обмена и Ctrl+V.

    ``ydotool type`` печатает по keycode в жёстко зашитой US-раскладке и
    превращает кириллицу в мусор («ю ю-»). Поэтому Unicode-текст кладём в
    буфер обмена (``wl-copy``) и посылаем Ctrl+V через ``ydotool key``.
    Прежнее содержимое буфера восстанавливается после вставки.
    """
    if not shutil.which("wl-copy"):
        return False
    socket_path = _ydotool_socket_path()
    if not (shutil.which("ydotool") and _ensure_ydotoold(socket_path)):
        return False

    # Сохраняем прежний буфер, чтобы вернуть его после вставки.
    old: Optional[str] = None
    if shutil.which("wl-paste"):
        try:
            res = subprocess.run(
                ["wl-paste", "--no-newline"],
                timeout=5,
                env=env,
                capture_output=True,
                text=True,
            )
            if res.returncode == 0:
                old = res.stdout
        except Exception as e:  # noqa: BLE001
            logger.debug(f"wl-paste: {e}")

    env_yd = dict(env)
    env_yd["YDOTOOL_SOCKET"] = socket_path
    try:
        # wl-copy форкает ребёнка, который держит унаследованный PIPE, поэтому
        # capture_output приводит к вечному ожиданию EOF и таймауту. Текст
        # передаём через stdin, потоки отправляем в DEVNULL.
        res = subprocess.run(
            ["wl-copy"],
            input=text,
            timeout=5,
            env=env,
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if res.returncode != 0:
            logger.warning("⚠️ wl-copy не сработал (код %s)", res.returncode)
            return False

        # Ctrl+V: 29 = KEY_LEFTCTRL, 47 = KEY_V.
        res = subprocess.run(
            ["ydotool", "key", "29:1", "47:1", "47:0", "29:0"],
            timeout=10,
            env=env_yd,
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            logger.warning(
                "⚠️ ydotool key (Ctrl+V) не сработал: %s",
                (res.stderr or "").strip()[:200],
            )
            return False
    except Exception as e:  # noqa: BLE001
        logger.error(f"❌ Вставка через буфер обмена: {e}")
        return False

    # Даём приложению прочитать буфер, затем возвращаем прежнее содержимое.
    if old is not None:
        time.sleep(0.4)
        try:
            subprocess.run(
                ["wl-copy"],
                input=old,
                timeout=5,
                env=env,
                text=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as e:  # noqa: BLE001
            logger.debug(f"wl-copy (restore): {e}")
    return True


def _type_text(text: str) -> bool:
    """
    Печатает текст в активное окно.

    Порядок бэкендов:
      1) буфер обмена + Ctrl+V (wl-copy + ydotool key) — Unicode-safe и не
         зависит от раскладки (ydotool type печатает по keycode в US и ломает
         кириллицу);
      2) ydotool type (ASCII, Wayland/KDE, демон поднимается автоматически);
      3) wtype (wlroots);
      4) xdotool (X11/XWayland).
    True — если сработал хотя бы один.
    """
    if not text.strip():
        return True

    env = sanitized_env()

    # 1) Буфер обмена + Ctrl+V — единственный Unicode-безопасный путь.
    if _paste_via_clipboard(text, env):
        return True

    # 2) ydotool type — основной путь для ASCII на KDE Wayland
    if shutil.which("ydotool"):
        socket_path = _ydotool_socket_path()
        if _ensure_ydotoold(socket_path):
            env_yd = dict(env)
            env_yd["YDOTOOL_SOCKET"] = socket_path
            try:
                res = subprocess.run(
                    ["ydotool", "type", text],
                    timeout=30,
                    env=env_yd,
                    capture_output=True,
                    text=True,
                )
                if res.returncode == 0:
                    return True
                logger.warning(
                    "⚠️ ydotool не сработал: %s", (res.stderr or "").strip()[:200]
                )
            except Exception as e:  # noqa: BLE001
                logger.error(f"❌ ydotool: {e}")
        else:
            logger.warning(
                "⚠️ ydotoold недоступен (нет сокета %s). "
                "Запусти: systemctl --user enable --now ydotool.service",
                socket_path,
            )

    # 3) wtype — работает на wlroots-композиторах
    if shutil.which("wtype"):
        try:
            res = subprocess.run(
                ["wtype", text],
                timeout=10,
                env=env,
                capture_output=True,
                text=True,
            )
            if res.returncode == 0:
                return True
            logger.debug("wtype: %s", (res.stderr or "").strip()[:200])
        except Exception as e:  # noqa: BLE001
            logger.debug(f"wtype: {e}")

    # 4) xdotool — X11/XWayland
    if shutil.which("xdotool"):
        try:
            res = subprocess.run(
                ["xdotool", "type", "--", text],
                timeout=10,
                env=env,
                capture_output=True,
                text=True,
            )
            if res.returncode == 0:
                return True
            logger.debug("xdotool: %s", (res.stderr or "").strip()[:200])
        except Exception as e:  # noqa: BLE001
            logger.debug(f"xdotool: {e}")

    logger.error(
        "❌ Не удалось ввести текст ни одним способом. "
        "На KDE Wayland нужен запущенный ydotoold: "
        "systemctl --user enable --now ydotool.service"
    )
    return False


def _normalize_phrase(text: str) -> str:
    """Нормализует фразу для сравнения: нижний регистр, без пунктуации."""
    cleaned = re.sub(r"[^\w\s]+", " ", (text or "").lower(), flags=re.UNICODE)
    return " ".join(cleaned.split())


def _is_ignored_phrase(text: str, ignore_phrases: Optional[list[str]]) -> bool:
    """True, если фраза ЦЕЛИКОМ — эхо собственной озвучки JARVIS."""
    if not (text or "").strip():
        return False
    return not _strip_ignored_prefix(text, ignore_phrases).strip()


def _words_similar(a: str, b: str) -> bool:
    """Похожи ли два нормализованных слова (опечатки STT)."""
    if not a or not b:
        return False
    if a == b:
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def _strip_ignored_prefix(text: str, ignore_phrases: Optional[list[str]]) -> str:
    """Срезает в начале текста эхо озвучки JARVIS, возвращая остаток.

    STT часто склеивает объявление Джарвиса и реальную речь в один сегмент
    («Диктовки. Говорите текст. Так. Надо будет…»), поэтому недостаточно
    отбрасывать сегмент целиком — нужно убрать только эхо-префикс.
    """
    if not text or not ignore_phrases:
        return text

    matches = list(re.finditer(r"\w+", text, flags=re.UNICODE))
    if not matches:
        return text
    words = [_normalize_phrase(m.group(0)) for m in matches]

    best = 0
    for phrase in ignore_phrases:
        phrase_words = [
            _normalize_phrase(w)
            for w in re.findall(r"\w+", phrase or "", flags=re.UNICODE)
        ]
        phrase_words = [w for w in phrase_words if w]
        if not phrase_words:
            continue
        # Фраза могла быть распознана не с первого слова — пробуем все сдвиги.
        for start in range(len(phrase_words)):
            k = 0
            while (
                start + k < len(phrase_words)
                and k < len(words)
                and _words_similar(words[k], phrase_words[start + k])
            ):
                k += 1
            if k > best:
                best = k

    # Одно случайно совпавшее слово не считаем эхом.
    if best < 2:
        return text
    if best >= len(matches):
        return ""
    return text[matches[best].start() :].lstrip(" \t,.:;!?—-")


def dictation_loop(
    stt,
    on_text: Optional[Callable] = None,
    silence_timeout: float = 1.5,
    max_duration: int = 60,
    stop_phrase_check: Optional[Callable[[str], bool]] = None,
    stop_event: Optional[Callable[[], bool]] = None,
    ignore_phrases: Optional[list[str]] = None,
    idle_timeout: float = 10.0,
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
        ignore_phrases: Фразы, которые нужно пропускать (эхо собственной
            озвучки JARVIS, например объявление старта диктовки)
        idle_timeout: Автостоп после стольких секунд тишины (0 — выключено)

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
        # Открываем поток с fallback по каналам (часть устройств принимает
        # только моно), если STT-объект это умеет.
        if hasattr(stt, "open_input_stream"):
            stream = stt.open_input_stream(frames_per_buffer=2048)
            mic_channels = getattr(stt, "mic_channels", mic_channels)
        else:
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
            last_activity = time.time()

            while stream.is_active():
                if stop_event is not None and stop_event():
                    logger.info("🛑 stop_event сработал — завершаю диктовку")
                    break

                if time.time() - start_time > max_duration:
                    logger.info("⏱️ Макс. время диктовки")
                    break

                if idle_timeout and time.time() - last_activity > idle_timeout:
                    logger.info(f"⏱️ Тишина {idle_timeout:.0f} с — завершаю диктовку")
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
                    last_activity = time.time()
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
                            last_activity = time.time()

                            if text:
                                # Эхо объявления JARVIS в начале сегмента
                                # срезаем, оставляя реальную речь.
                                text = _strip_ignored_prefix(text, ignore_phrases)
                                if not text.strip():
                                    logger.info(
                                        "🔇 Сегмент — только эхо озвучки, пропускаю"
                                    )
                                    continue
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
        text = _strip_ignored_prefix(_transcribe(stt, segment), ignore_phrases)
        if text.strip() and (stop_phrase_check is None or not stop_phrase_check(text)):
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

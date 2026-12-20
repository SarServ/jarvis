"""Распознавание на экране: OCR текста и снимки для vision-LLM.

Два независимых пути:
  * OCR (этот модуль) — распознавание ТЕКСТА на экране через CLI `tesseract`.
    Работает офлайн, без языковой модели.
  * Vision — снимок экрана уходит в мультимодальную LLM
    (см. ``CommandExecutor._screen_vision``).

Снимок делается через Spectacle (KDE Plasma), с запасными вариантами
scrot/import. Все subprocess-и запускаются с sanitized_env().
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from typing import List, Optional

from jarvis._env import sanitized_env

logger = logging.getLogger(__name__)

# Языковые пакеты tesseract: rus+eng покрывают типичный экран.
DEFAULT_LANG = os.environ.get("JARVIS_OCR_LANG", "rus+eng")

# Ограничение объёма текста для озвучки (TTS не любит простыни).
MAX_SPEECH_CHARS = 800


def _capture_command(area: bool, out_path: str) -> Optional[List[str]]:
    """Возвращает argv для снимка экрана (или None, если нет инструмента)."""
    if shutil.which("spectacle"):
        flag = "-r" if area else "-f"
        return ["spectacle", flag, "-b", "-n", "-o", out_path]
    if shutil.which("scrot"):
        return ["scrot", "-s", out_path] if area else ["scrot", out_path]
    if shutil.which("import"):
        return ["import", "-window", "root", out_path]
    return None


def capture_screen_png(area: bool = False) -> Optional[str]:
    """Делает снимок экрана в PNG и возвращает путь к файлу.

    Возвращает None, если нет инструмента или снимок не удался. Регион
    (``area=True``) требует интерактивного выбора — таймаут больше.
    """
    out_path = tempfile.NamedTemporaryFile(suffix=".png", delete=False).name
    cmd = _capture_command(area, out_path)
    if cmd is None:
        logger.warning("⚠️ Нет инструмента для снимка экрана (spectacle/scrot/import)")
        try:
            os.unlink(out_path)
        except OSError:
            pass
        return None

    try:
        res = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60 if area else 15,
            env=sanitized_env(),
        )
    except (OSError, subprocess.SubprocessError) as e:
        logger.warning("⚠️ Не удалось сделать снимок экрана: %s", e)
        res = None

    if (
        res is not None
        and res.returncode == 0
        and os.path.exists(out_path)
        and os.path.getsize(out_path) > 0
    ):
        return out_path

    try:
        os.unlink(out_path)
    except OSError:
        pass
    return None


def ocr_image(path: str, lang: Optional[str] = None) -> str:
    """Распознаёт текст на изображении через CLI tesseract.

    Возвращает распознанный текст (возможно пустой). Если tesseract не
    установлен — логирует подсказку и возвращает пустую строку.
    """
    if not shutil.which("tesseract"):
        logger.warning(
            "⚠️ tesseract не найден. Установи: pacman -S tesseract tesseract-data-rus"
        )
        return ""

    cmd = ["tesseract", path, "stdout", "-l", lang or DEFAULT_LANG]
    try:
        res = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=60,
            env=sanitized_env(),
        )
    except (OSError, subprocess.SubprocessError) as e:
        logger.warning("⚠️ Ошибка OCR: %s", e)
        return ""

    if res.returncode != 0:
        logger.warning("⚠️ tesseract вернул код %s", res.returncode)
        return ""

    text = res.stdout.decode("utf-8", "replace") if res.stdout else ""
    # tesseract разделяет строки \n, между словами может быть мусор.
    return text.strip()


def recognize_screen(area: bool = False, lang: Optional[str] = None) -> Optional[str]:
    """Снимок экрана + OCR. Возвращает текст или None, если снимок не удался."""
    path = capture_screen_png(area=area)
    if path is None:
        return None
    try:
        return ocr_image(path, lang=lang)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def limit_for_speech(text: str, limit: int = MAX_SPEECH_CHARS) -> str:
    """Сворачивает пробелы и обрезает слишком длинный текст для озвучки."""
    collapsed = " ".join(text.split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[:limit].rstrip() + "…"

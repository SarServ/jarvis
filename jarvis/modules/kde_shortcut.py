#!/usr/bin/env python3
"""Установка глобального хоткея KDE Plasma для диктовки.

Plasma 6 удалил ``khotkeys``, поэтому командно-шорткаты делаются через
``.desktop``-файл с ``X-KDE-GlobalAccel-CommandShortcut=true`` и
``Actions=``. Демон ``kglobalacceld`` подхватывает такой файл из
``~/.local/share/applications``, регистрирует действия, а сама привязка
клавиш хранится в ``~/.config/kglobalshortcutsrc`` в группе
``[services][<desktop-id>]`` в формате ``Action=Имя\\t<клавиша>``.
"""

import logging
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from jarvis._env import sanitized_env

logger = logging.getLogger(__name__)

DEFAULT_SHORTCUT = "Meta+Alt+D"
DESKTOP_ID = "jarvis-dictation.desktop"
APP_NAME = "JARVIS Dictation"
ACTION_NAME = "Dictation"


def _applications_dir() -> Path:
    """Каталог пользовательских .desktop-файлов ($XDG_DATA_HOME)."""
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share"
    )
    path = Path(base) / "applications"
    path.mkdir(parents=True, exist_ok=True)
    return path


def dictation_exec() -> str:
    """Команда, которую запускает хоткей (toggle-режим диктовки)."""
    return f"{shlex.quote(sys.executable)} -m jarvis.cli dictation --toggle"


def desktop_file_content(exec_cmd: Optional[str] = None) -> str:
    """Содержимое .desktop-файла с командно-шорткатом диктовки."""
    cmd = exec_cmd or dictation_exec()
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={APP_NAME}\n"
        "Comment=Голосовой ввод текста в активное поле\n"
        f"Exec={cmd}\n"
        "Icon=jarvis-ai\n"
        "Terminal=false\n"
        "NoDisplay=true\n"
        f"Actions={ACTION_NAME};\n"
        "X-KDE-GlobalAccel-CommandShortcut=true\n"
        "\n"
        f"[Desktop Action {ACTION_NAME}]\n"
        f"Name={APP_NAME}\n"
        f"Exec={cmd}\n"
    )


def install(
    combo: Optional[str] = DEFAULT_SHORTCUT, exec_cmd: Optional[str] = None
) -> Path:
    """Ставит .desktop и (если задан combo) привязывает клавишу.

    Returns:
        Путь к установленному .desktop-файлу.
    """
    path = _applications_dir() / DESKTOP_ID
    path.write_text(desktop_file_content(exec_cmd), encoding="utf-8")
    _run(["kbuildsycoca6"])
    if combo:
        if set_shortcut(combo):
            _reload()
    return path


def set_shortcut(combo: str, desktop_id: str = DESKTOP_ID) -> bool:
    """Записывает привязку клавиши в kglobalshortcutsrc через kwriteconfig."""
    kwrite = shutil.which("kwriteconfig6") or shutil.which("kwriteconfig5")
    if not kwrite:
        logger.warning("⚠️ kwriteconfig6/5 не найден — назначь клавишу вручную")
        return False
    res = _run(
        [
            kwrite,
            "--file",
            "kglobalshortcutsrc",
            "--group",
            "services",
            "--group",
            desktop_id,
            "--key",
            ACTION_NAME,
            f"{APP_NAME}\t{combo}",
        ]
    )
    return res is not None and res.returncode == 0


def _reload() -> None:
    """Пытается перезапустить kglobalacceld, чтобы привязка применилась."""
    for cmd in (["kquitapp6", "kglobalacceld"], ["kquitapp5", "kglobalacceld"]):
        if _run(cmd) is not None:
            return


def _run(cmd: List[str]):
    """Запускает команду в санированном окружении (best-effort)."""
    try:
        return subprocess.run(cmd, timeout=10, env=sanitized_env(), capture_output=True)
    except (OSError, subprocess.SubprocessError):
        return None

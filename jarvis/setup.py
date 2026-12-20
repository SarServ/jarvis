#!/usr/bin/env python3
"""Мастер настройки JARVIS"""

import sys
import shutil
import subprocess
from pathlib import Path

from jarvis._env import sanitized_env


def _check_installed(cmd: str) -> bool:
    """Проверяет что команда установлена"""
    return shutil.which(cmd) is not None


def _prompt_yes_no(prompt: str, default: bool = True) -> bool:
    """Да/нет вопрос"""
    hint = "Y/n" if default else "y/N"
    val = input(f"  {prompt} ({hint}): ").strip().lower()
    if not val:
        return default
    return val.startswith("y")


def step_system_deps():
    """Проверка системных зависимостей"""
    print("\n  ── Системные зависимости ──")
    needed = {
        "mpv": "Плеер для TTS (mpv)",
        "ffplay": "Плеер для TTS (ffmpeg)",
        "paplay": "Плеер для TTS (pulseaudio)",
        "grimblast": "Скриншоты (Hyprland)",
        "hyprctl": "Hyprland WM",
        "pactl": "Управление громкостью (pulseaudio)",
    }
    all_ok = True
    for cmd, desc in needed.items():
        found = _check_installed(cmd)
        status = "✅" if found else "⚠️"
        if not found:
            all_ok = False
        print(f"     {status} {cmd} — {desc}")

    if not all_ok:
        print(
            "  Некоторые утилиты не найдены. Это не критично, но часть команд может не работать."
        )
    return all_ok


VOSK_MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-ru-0.22.zip"


def _download_vosk_model(dest_dir: Path) -> None:
    """Скачивает и распаковывает vosk-model-small-ru в ~/models/vosk."""
    import zipfile

    import requests

    dest_dir.mkdir(parents=True, exist_ok=True)
    zip_path = dest_dir / "vosk-model-small-ru.zip"
    print(f"     ⏬ {VOSK_MODEL_URL}")
    try:
        with requests.get(VOSK_MODEL_URL, stream=True, timeout=60) as r:
            r.raise_for_status()
            with open(zip_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=1 << 16):
                    f.write(chunk)
        with zipfile.ZipFile(zip_path) as zf:
            # filter="data" отбрасывает ../-пути и абсолютные цели из архива
            zf.extractall(dest_dir, filter="data")  # type: ignore[call-arg]  # есть с 3.12, стабы mypy старше
    except Exception as e:
        print(f"     ❌ Не удалось скачать Vosk модель: {e}")
        return
    finally:
        zip_path.unlink(missing_ok=True)
    print(f"     ✅ Vosk модель распакована в {dest_dir}")


def step_models():
    """Проверка/установка моделей"""
    print("\n  ── Модели Vosk и Piper ──")

    vosk_dir = Path.home() / "models" / "vosk"
    piper_dir = Path.home() / "models" / "piper"

    if vosk_dir.exists() and list(vosk_dir.iterdir()):
        print(f"     ✅ Vosk: {vosk_dir}")
    else:
        print(f"     ⚠️  Vosk модель не найдена в {vosk_dir}")
        if _prompt_yes_no("Скачать Vosk модель (~45MB)?"):
            _download_vosk_model(vosk_dir)

    if piper_dir.exists() and list(piper_dir.iterdir()):
        print(f"     ✅ Piper: {piper_dir}")
    else:
        print(f"     ⚠️  Piper модель не найдена в {piper_dir}")
        if _prompt_yes_no("Скачать Piper голос Dmitri (~50MB)?"):
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "jarvis",
                    "voice",
                    "download",
                    "ru_RU-dmitri-medium",
                ],
                cwd=Path(__file__).parent.parent,
                env=sanitized_env(),
            )


def step_python_deps():
    """Проверка Python зависимостей"""
    print("\n  ── Python зависимости ──")
    needed = {
        "yaml": "PyYAML",
        "vosk": "Vosk STT",
        "pyaudio": "PyAudio",
        "numpy": "NumPy",
        "anthropic": "Anthropic SDK",
        "requests": "HTTP",
        "gtts": "gTTS",
        "torch": "PyTorch (для VAD)",
    }
    for mod, desc in needed.items():
        try:
            __import__(mod)
            print(f"     ✅ {mod} — {desc}")
        except ImportError:
            print(f"     ❌ {mod} — {desc} (установи: pip install {mod})")


def step_env():
    """Проверка .env файла"""
    print("\n  ── Переменные окружения ──")
    env_path = Path(".env")
    if env_path.exists():
        print("     ✅ .env найден")
        # Проверяем что ключи не плейсхолдеры
        content = env_path.read_text()
        if "${" in content:
            print("     ⚠️  В .env есть незаполненные плейсхолдеры ${VAR}")
    else:
        print("     ⚠️  .env не найден")
        if Path(".env.example").exists():
            if _prompt_yes_no("Создать .env из .env.example?"):
                shutil.copy(".env.example", ".env")
                print("     ✅ .env создан. Заполни ключи!")


def _load_raw_config(path: Path) -> dict:
    """Читает config.yaml как есть (сохраняя ${VAR}-плейсхолдеры).

    Если файла нет — берёт за основу config.example.yaml.
    """
    import yaml

    source = path if path.exists() else Path("config.example.yaml")
    if source.exists():
        try:
            data = yaml.safe_load(source.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001 — мастер не должен падать
            print(f"     ⚠️  Не удалось прочитать {source}: {e}")
            data = None
        if isinstance(data, dict):
            return data
    return {}


def _save_raw_config(path: Path, data: dict) -> None:
    """Пишет конфиг с сохранением юникода (кириллица) и порядка ключей."""
    import yaml

    path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def step_llm_config():
    """Интерактивная настройка LLM, включая свой OpenAI-совместимый сервер."""
    print("\n  ── Языковая модель (LLM) ──")
    config_path = Path("config.yaml")
    data = _load_raw_config(config_path)
    current = data.get("llm", {}).get("provider", "?")
    print(f"     Текущий провайдер: {current}")

    if not _prompt_yes_no("Настроить LLM сейчас?", default=False):
        return

    from jarvis.cli_helpers import select_provider_interactive

    try:
        provider, override = select_provider_interactive(data)
    except SystemExit:
        print("     ⏭️  Настройка LLM пропущена")
        return

    llm = data.setdefault("llm", {})
    llm["provider"] = provider
    llm.setdefault(provider, {}).update(override)
    _save_raw_config(config_path, data)
    print(f"     ✅ LLM сохранён в {config_path} ({provider})")


def step_stt_config():
    """Настройка STT, включая распознавание на OpenAI-совместимом сервере."""
    print("\n  ── Распознавание речи (STT) ──")
    config_path = Path("config.yaml")
    data = _load_raw_config(config_path)
    current = data.get("stt", {}).get("engine", "whisper")
    print(f"     Текущий движок: {current}")

    if not _prompt_yes_no("Настроить STT сейчас?", default=False):
        return

    print("     1. Локальный Whisper (faster-whisper)")
    print("     2. Локальный Vosk")
    print("     3. Свой OpenAI-совместимый сервер (распознавание по HTTP)")
    choice = input("     👉 Выбери вариант (1-3) [1]: ").strip() or "1"

    stt = data.setdefault("stt", {})
    if choice == "2":
        stt["engine"] = "vosk"
    elif choice == "3":
        from jarvis.cli_helpers import (
            _fetch_openai_models,
            _input_str,
            _pick_model,
        )

        stt["engine"] = "openai"
        ocfg = stt.setdefault("openai", {})
        base_url = _input_str(
            "     base URL сервера (напр. http://127.0.0.1:8081/v1)",
            ocfg.get("base_url", "http://127.0.0.1:8081/v1"),
        )
        ocfg["base_url"] = base_url.rstrip("/")
        api_key = input("     API-ключ (Enter, если не требуется): ").strip()
        ocfg["api_key"] = api_key or None

        print(f"     🔍 Проверяю {ocfg['base_url']}...")
        models = _fetch_openai_models(ocfg["base_url"], api_key)
        if models:
            print(f"     ✅ Сервер отвечает. Моделей: {len(models)}")
            ocfg["model"] = _pick_model(models, "     👉 Выбери модель распознавания")
        else:
            print("     ⚠️  Список моделей не получен — введи вручную")
            ocfg["model"] = _input_str(
                "     ✏️  Модель распознавания", ocfg.get("model", "whisper-1")
            )
        ocfg["language"] = _input_str(
            "     Язык распознавания", ocfg.get("language", "ru")
        )
    else:
        stt["engine"] = "whisper"

    _save_raw_config(config_path, data)
    print(f"     ✅ STT сохранён в {config_path} (engine={stt['engine']})")


def setup_wizard():
    """Запуск мастера настройки"""
    print()
    print("╔" + "═" * 46 + "╗")
    print("║     🔧  МАСТЕР НАСТРОЙКИ JARVIS        ║")
    print("╚" + "═" * 46 + "╝")

    step_system_deps()
    step_python_deps()
    step_env()
    step_llm_config()
    step_stt_config()
    step_models()

    print()
    print("╔" + "═" * 46 + "╗")
    print("║     ✅  НАСТРОЙКА ЗАВЕРШЕНА             ║")
    print("╚" + "═" * 46 + "╝")
    print()
    print("  Запуск: jarvis run")
    print("  Или:    python3 -m jarvis run")


if __name__ == "__main__":
    setup_wizard()

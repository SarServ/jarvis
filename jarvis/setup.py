#!/usr/bin/env python3
"""Мастер настройки JARVIS"""

import os
import shutil
from pathlib import Path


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
    """Проверка системных зависимостей (KDE Plasma)."""
    print("\n  ── Системные зависимости (KDE Plasma) ──")
    needed = {
        "mpv": "Плеер для TTS (mpv)",
        "ffplay": "Плеер для TTS (ffmpeg)",
        "paplay": "Плеер для TTS (pulseaudio)",
        "spectacle": "Скриншоты (KDE Plasma)",
        "pactl": "Управление громкостью (pulseaudio)",
        "ydotool": "Ввод текста при диктовке (KDE Wayland)",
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


SILERO_MODEL_BASE_URL = "https://models.silero.ai/models/tts/ru"


def _silero_cache_dir() -> Path:
    """Каталог кэша моделей Silero (тот же, что у SileroTTS)."""
    return Path(
        os.environ.get("JARVIS_SILERO_DIR")
        or (Path.home() / ".local" / "share" / "jarvis" / "silero")
    )


def _download_silero_model(dest_dir: Path, model: str = "v5_ru") -> None:
    """Скачивает модель Silero TTS v5 в локальный кэш."""
    import requests

    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{model}.pt"
    url = f"{SILERO_MODEL_BASE_URL}/{model}.pt"
    print(f"     ⏬ {url}")
    try:
        with requests.get(url, stream=True, timeout=120) as r:
            r.raise_for_status()
            tmp = Path(str(dest) + ".part")
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(chunk_size=1 << 20):
                    f.write(chunk)
            tmp.replace(dest)
    except Exception as e:  # noqa: BLE001 — мастер не должен падать
        print(f"     ❌ Не удалось скачать модель Silero: {e}")
        return
    print(f"     ✅ Модель Silero: {dest}")


def step_models():
    """Проверка/установка модели TTS (Silero v5)."""
    print("\n  ── Голосовая модель (Silero TTS v5) ──")

    cache_dir = _silero_cache_dir()
    model = "v5_ru"
    model_path = cache_dir / f"{model}.pt"

    if model_path.exists():
        print(f"     ✅ Silero: {model_path}")
    else:
        print(f"     ⚠️  Модель Silero не найдена в {cache_dir}")
        if _prompt_yes_no("Скачать модель Silero v5_ru (~60MB)?"):
            _download_silero_model(cache_dir, model)


def step_python_deps():
    """Проверка Python зависимостей"""
    print("\n  ── Python зависимости ──")
    needed = {
        "yaml": "PyYAML",
        "pyaudio": "PyAudio",
        "numpy": "NumPy",
        "anthropic": "Anthropic SDK",
        "requests": "HTTP",
        "gtts": "gTTS",
        "torch": "PyTorch (для VAD и Silero TTS)",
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
    current = data.get("stt", {}).get("engine", "openai")
    print(f"     Текущий движок: {current}")

    if not _prompt_yes_no("Настроить STT сейчас?", default=False):
        return

    print("     1. Локальный Whisper (faster-whisper)")
    print("     2. Свой OpenAI-совместимый сервер (распознавание по HTTP)")
    choice = input("     👉 Выбери вариант (1-2) [2]: ").strip() or "2"

    stt = data.setdefault("stt", {})
    if choice == "1":
        stt["engine"] = "whisper"
    else:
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

    _save_raw_config(config_path, data)
    print(f"     ✅ STT сохранён в {config_path} (engine={stt['engine']})")


# Голоса Silero TTS v5 (модели v5_ru … v5_6_ru)
SILERO_VOICES = ("aidar", "baya", "kseniya", "xenia", "eugene")


def step_tts_config():
    """Настройка TTS (Silero v5): выбор голоса."""
    print("\n  ── Синтез речи (TTS) ──")
    config_path = Path("config.yaml")
    data = _load_raw_config(config_path)
    tts = data.setdefault("tts", {})
    silero = tts.get("silero", {})
    current_speaker = silero.get("speaker", "baya")
    print(
        f"     Текущий движок: {tts.get('engine', 'silero')}, голос: {current_speaker}"
    )

    if not _prompt_yes_no("Настроить голос Silero сейчас?", default=False):
        return

    print("     Доступные голоса Silero v5:")
    for i, voice in enumerate(SILERO_VOICES, 1):
        print(f"       {i}. {voice}")
    choice = input(
        f"     👉 Выбери голос (1-{len(SILERO_VOICES)}) [текущий {current_speaker}]: "
    ).strip()
    if choice.isdigit() and 1 <= int(choice) <= len(SILERO_VOICES):
        speaker = SILERO_VOICES[int(choice) - 1]
    elif choice:
        speaker = choice
    else:
        speaker = current_speaker

    tts["engine"] = "silero"
    silero = tts.setdefault("silero", {})
    silero.setdefault("model", "v5_ru")
    silero["speaker"] = speaker
    _save_raw_config(config_path, data)
    print(f"     ✅ TTS сохранён в {config_path} (engine=silero, speaker={speaker})")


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
    step_tts_config()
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

#!/usr/bin/env python3
"""
CLI для JARVIS — голосового ассистента

Использование:
  jarvis run                          # запуск (по умолчанию)
  jarvis run -p ollama                # с конкретным провайдером
  jarvis run --mode continuous        # без wake word
  jarvis run --mode classic           # с wake word (по умолчанию)
  jarvis run --wake-mode vad          # VAD-буфер для wake word
  jarvis run --mute                   # сразу в mute
  jarvis run --dry-run                # проверка без микро
  jarvis setup                        # мастер настройки
  jarvis test                         # тест модулей
  jarvis doctor                       # диагностика окружения
  jarvis presets                      # управление пресетами
  jarvis voice list                   # список голосов Silero
  jarvis voice download v5_ru         # скачать модель Silero
  jarvis dictation                    # режим диктовки
  jarvis dictation --toggle           # старт/стоп по хоткею
  jarvis dictation --setup-shortcut   # назначить хоткей KDE Plasma
  jarvis notes add "купить хлеб"      # создать заметку
  jarvis notes list                   # список заметок
  jarvis notes search "хлеб"          # поиск по заметкам
  jarvis screen read                  # распознать текст на экране (OCR)
  jarvis service install              # systemd --user unit
  jarvis service remove               # удалить systemd unit
  jarvis -v                           # verbose режим
"""

import os
import re
import sys
import argparse
import subprocess
from pathlib import Path

from jarvis._env import sanitized_env


def _is_newer(latest: str, current: str) -> bool:
    """Сравнение 'v2.7.0' vs '2.6.2' по числовым сегментам.
    Битые строки → False (не апгрейдим по мусору)."""

    def parts(v: str) -> tuple[int, ...] | None:
        nums = re.findall(r"\d+", v.lstrip("v"))
        return tuple(int(x) for x in nums) if nums else None

    a, b = parts(latest), parts(current)
    if not a or not b:
        return False
    return a > b


def cmd_update(args):
    """Проверка новой версии на GitHub Releases."""
    import requests

    current = _version().removeprefix("JARVIS ")
    try:
        r = requests.get(
            "https://api.github.com/repos/casha-cashu/jarvis/releases/latest",
            timeout=10,
        )
        r.raise_for_status()
        latest = (r.json().get("tag_name") or "").lstrip("v")
    except Exception as e:
        print(f"❌ Не удалось проверить обновления: {e}")
        sys.exit(1)

    if not _is_newer(latest, current):
        print(f"✅ У тебя свежая версия: {current} (последний релиз: {latest})")
        return

    print(f"⬆️  Доступна новая версия: {latest} (у тебя {current})")
    print(f"   https://github.com/casha-cashu/jarvis/releases/tag/v{latest}")
    print("   Обновление: пакеты — скачать и поставить; исходники — git pull")
    print("   + bash install.sh")


def _version() -> str:
    try:
        from importlib.metadata import version

        return f"JARVIS {version('jarvis-voice-assistant')}"
    except Exception:
        return "JARVIS (не установлен как пакет — версия недоступна)"


def cmd_run(args):
    """Запуск голосового ассистента"""
    from jarvis import Jarvis

    # Пресет
    provider_config = None
    provider = args.provider

    if args.preset:
        from jarvis.presets import load_presets

        presets = load_presets()
        if args.preset in presets:
            p = presets[args.preset]
            provider = p["provider"]
            provider_config = p["config"]
        else:
            print(f"❌ Пресет «{args.preset}» не найден")
            sys.exit(1)

    # Режимы передаются в Jarvis
    extra = {
        "continuous": args.mode == "continuous",
        "muted": args.mute,
        "wake_mode": args.wake_mode,
    }

    jarvis = Jarvis(
        config_path=args.config,
        verbose=args.verbose,
        provider=provider,
        provider_config=provider_config,
        **extra,
    )
    jarvis.initialize()
    jarvis.run()


def cmd_telegram(args):
    """Запуск Telegram-бота (удалённый доступ к JARVIS)."""
    from jarvis import telegram_bot
    from jarvis.config_loader import ConfigLoader

    cfg = ConfigLoader(args.config).load()
    tg = cfg.get("telegram", {})
    if not tg.get("enabled"):
        print("⚠️  Telegram-бот выключен: config.yaml → telegram.enabled: true")
        sys.exit(1)
    telegram_bot.main(cfg, args.config)


def cmd_doctor(args):
    """Диагностика окружения (конфиг, аудио, модели, LLM)."""
    from jarvis.doctor import exit_code, print_report, run_checks

    print("🩺 JARVIS doctor")
    checks = run_checks(args.config)
    print_report(checks)
    sys.exit(exit_code(checks))


def cmd_bugreport(args):
    """Сборка диагностического отчета для багрепортов."""
    from jarvis.modules.diagnostics import create_bugreport

    print("🔍 Сборка диагностического пакета...")
    zip_path = create_bugreport(
        config_path=getattr(args, "config", None),
        output_dir=getattr(args, "output", None),
    )
    print(f"📦 Диагностический отчет сформирован:\n   {zip_path}")
    print("   (Все пароли, токены и API-ключи автоматически удалены)")


def cmd_setup(args):
    """Мастер настройки ассистента"""
    from jarvis.setup import setup_wizard

    setup_wizard()


def cmd_test(args):
    """Запуск тестов (режим dry-run)"""
    from jarvis import Jarvis
    from jarvis.presets import load_presets

    provider = args.provider
    provider_config = None

    if args.preset:
        presets = load_presets()
        if args.preset in presets:
            p = presets[args.preset]
            provider = p["provider"]
            provider_config = p["config"]

    jarvis = Jarvis(
        config_path=args.config,
        verbose=True,
        dry_run=True,
        provider=provider,
        provider_config=provider_config,
    )
    try:
        jarvis.initialize()
        print("\n✅ Тест пройден — все модули инициализированы")
    except Exception as e:
        print(f"\n❌ Ошибка: {e}")
        sys.exit(1)


def cmd_presets(args):
    """Управление пресетами провайдеров"""
    from jarvis.presets import load_presets, save_presets, select_preset_or_create

    if args.delete:
        presets = load_presets()
        if args.delete in presets:
            del presets[args.delete]
            save_presets(presets)
            print(f"✅ Пресет «{args.delete}» удалён")
        else:
            print(f"❌ Пресет «{args.delete}» не найден")
        return

    if args.list:
        presets = load_presets()
        if not presets:
            print("📭 Нет сохранённых пресетов")
            return
        print(f"📋 Сохранённые пресеты ({len(presets)}):")
        for name, p in presets.items():
            print(f"   • {name} ({p['provider']}: {p['config'].get('model', '?')})")
        return

    # Интерактивный режим
    select_preset_or_create()


def cmd_voice(args):
    """Управление TTS голосами (Silero v5)"""

    if args.action == "list":
        from jarvis.modules.tts import SileroTTS

        print("📋 Голоса Silero TTS v5 (модель v5_ru):")
        for voice in SileroTTS.VOICES:
            print(f"   • {voice}")
        print("\nГолос задаётся в config.yaml: tts.silero.speaker")
        return

    if args.action == "download":
        import requests

        model = args.model or "v5_ru"
        cache_dir = Path(
            os.environ.get("JARVIS_SILERO_DIR")
            or (Path.home() / ".local" / "share" / "jarvis" / "silero")
        )
        cache_dir.mkdir(parents=True, exist_ok=True)
        dest = cache_dir / f"{model}.pt"
        if dest.exists():
            print(f"✅ Модель {model} уже установлена: {dest}")
            return

        url = f"https://models.silero.ai/models/tts/ru/{model}.pt"
        print(f"⏬ Скачиваю модель Silero {model}...")
        r = requests.get(url, stream=True, timeout=120)
        if r.status_code != 200:
            print(f"❌ Не удалось скачать (HTTP {r.status_code}): {url}")
            sys.exit(1)
        tmp = Path(str(dest) + ".part")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 20):
                f.write(chunk)
        tmp.replace(dest)
        print(f"✅ Модель {model} установлена: {dest}")


def cmd_dictation(args):
    """Режим диктовки (голосовой ввод текста в активное окно).

    Без флагов — обычная сессия. Флаги для глобального хоткея:
    ``--toggle`` (старт/стоп), ``--stop``, ``--status``, ``--setup-shortcut``.
    """
    from jarvis.modules import dictation as dmod

    # Установка хоткея не требует запуска аудио/LLM
    if getattr(args, "setup_shortcut", False):
        from jarvis.modules import kde_shortcut

        combo = getattr(args, "shortcut", None) or kde_shortcut.DEFAULT_SHORTCUT
        path = kde_shortcut.install(combo)
        print(f"✅ Хоткей диктовки: {combo}")
        print(f"   .desktop: {path}")
        print("   Проверь: System Settings → Shortcuts → JARVIS Dictation")
        return

    if getattr(args, "status", False):
        pid = dmod.read_dictation_pid()
        if pid:
            print(f"🎤 Диктовка активна (PID {pid})")
        else:
            print("⏹ Диктовка не запущена")
        return

    if getattr(args, "stop", False):
        if dmod.stop_dictation():
            print("⏹ Диктовка остановлена")
        else:
            print("ℹ️ Диктовка не запущена")
        return

    if getattr(args, "toggle", False) and dmod.is_dictation_running():
        dmod.stop_dictation()
        print("⏹ Диктовка остановлена")
        return

    from jarvis import Jarvis

    jarvis = Jarvis(
        config_path=args.config,
        verbose=args.verbose,
        provider=getattr(args, "provider", None),
        muted=True,
        dry_run=False,
    )
    jarvis.initialize()
    print("\n" + "=" * 50)
    print("   📝 JARVIS — Режим диктовки")
    print("   Голосовой ввод в активное окно")
    print("   Нажмите Ctrl+C для выхода")
    print("=" * 50 + "\n")

    try:
        result = dmod.run_dictation_session(jarvis.stt)
        print(f"\n✅ Диктовка завершена, {len(result.split())} слов.")
    except KeyboardInterrupt:
        print("\n⏹ Диктовка прервана.")
    except Exception as e:
        print(f"\n❌ Ошибка: {e}")
        sys.exit(1)


def cmd_notes(args) -> None:
    """Заметки: создание, список, поиск, удаление (CLI)."""
    from jarvis.modules import notes

    action = args.action
    text = (args.text or "").strip()

    if action == "add":
        if not text:
            print('❌ Укажите текст: jarvis notes add "текст заметки"')
            sys.exit(1)
        note_id = notes.add_note(text)
        print(f"✅ Заметка сохранена (#{note_id}): {text}")
        return

    if action == "list":
        print(notes.format_list(notes.list_notes()))
        return

    if action == "search":
        if not text:
            print('❌ Укажите запрос: jarvis notes search "запрос"')
            sys.exit(1)
        print(notes.format_search(text, notes.search_notes(text)))
        return

    if action == "delete":
        if not text.isdigit():
            print("❌ Укажите ID заметки: jarvis notes delete 3")
            sys.exit(1)
        if notes.delete_note(int(text)):
            print("🗑 Заметка удалена")
        else:
            print("ℹ️ Заметка не найдена")
        return


def cmd_screen(args) -> None:
    """Распознавание текста на экране (OCR через tesseract)."""
    from jarvis.modules.screen_ocr import recognize_screen, limit_for_speech

    action = args.action
    if action == "read":
        text = recognize_screen(area=args.area)
        if text is None:
            print("❌ Не удалось сделать снимок экрана (нужен spectacle/scrot/import)")
            sys.exit(1)
        cleaned = limit_for_speech(text)
        if not cleaned:
            print("ℹ️ На экране не распознан текст")
            return
        print(cleaned)
        return

    print(f"❌ Неизвестное действие: {action}")
    sys.exit(1)


def _has_systemd() -> bool:
    """Проверяет, доступен ли systemctl"""
    try:
        import subprocess

        r = subprocess.run(
            ["systemctl", "--version"],
            capture_output=True,
            timeout=3,
            env=sanitized_env(),
        )
        return r.returncode == 0
    except Exception:
        return False


def cmd_service(args):
    """Управление systemd-сервисом (только Linux с systemd)"""
    if sys.platform != "linux" or not _has_systemd():
        print("❌ systemd-сервис доступен только на Linux с systemd")
        sys.exit(1)

    if args.action == "install":
        unit_content = f"""[Unit]
Description=JARVIS Voice Assistant
After=sound.target

[Service]
Type=simple
ExecStart={sys.executable} -m jarvis run --preset default
WorkingDirectory={Path.cwd()}
Restart=always
RestartSec=5
EnvironmentFile={Path.cwd() / ".env"}
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=default.target
"""
        unit_dir = Path.home() / ".config" / "systemd" / "user"
        unit_dir.mkdir(parents=True, exist_ok=True)
        unit_path = unit_dir / "jarvis.service"
        unit_path.write_text(unit_content)
        subprocess.run(
            ["systemctl", "--user", "daemon-reload"],
            capture_output=True,
            env=sanitized_env(),
        )
        print(f"✅ systemd unit установлен: {unit_path}")
        print("   Запуск: systemctl --user start jarvis")
        print("   Автостарт: systemctl --user enable jarvis")
        print("   Логи: journalctl --user -u jarvis -f")

    elif args.action == "remove":
        unit_path = Path.home() / ".config" / "systemd" / "user" / "jarvis.service"
        if unit_path.exists():
            subprocess.run(
                ["systemctl", "--user", "stop", "jarvis"],
                capture_output=True,
                env=sanitized_env(),
            )
            subprocess.run(
                ["systemctl", "--user", "disable", "jarvis"],
                capture_output=True,
                env=sanitized_env(),
            )
            unit_path.unlink()
            subprocess.run(
                ["systemctl", "--user", "daemon-reload"],
                capture_output=True,
                env=sanitized_env(),
            )
            print("✅ Сервис удалён")
        else:
            print("❌ Сервис не найден")

    elif args.action == "status":
        subprocess.run(["systemctl", "--user", "status", "jarvis"], env=sanitized_env())


def main():
    parser = argparse.ArgumentParser(
        prog="jarvis",
        description="JARVIS — голосовой ассистент для Linux",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Примеры:
  jarvis run                         # запуск с меню выбора
  jarvis run -p ollama               # Ollama без меню
  jarvis run --preset home           # загрузить пресет home
  jarvis run --mode continuous       # без wake word
  jarvis run --dry-run               # проверка конфига
  jarvis setup                       # мастер настройки
  jarvis voice download v5_ru        # скачать модель Silero TTS
  jarvis service install             # автозапуск при старте
        """,
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Подробные логи (режим разработчика)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=_version(),
        help="Показать версию и выйти",
    )

    sub = parser.add_subparsers(dest="command", help="Команда")

    # ── run ──
    p_run = sub.add_parser("run", help="Запустить ассистента (по умолчанию)")
    p_run.add_argument(
        "-p",
        "--provider",
        choices=["ollama", "openai", "openrouter", "anthropic"],
        help="LLM провайдер (без меню)",
    )
    p_run.add_argument(
        "--preset", type=str, metavar="NAME", help="Загрузить пресет провайдера"
    )
    p_run.add_argument(
        "--mode",
        choices=["classic", "continuous"],
        default="classic",
        help="Режим: classic (wake word) или continuous (без wake word)",
    )
    p_run.add_argument(
        "--wake-mode",
        choices=["classic", "vad"],
        default="classic",
        help="Метод детекции wake word",
    )
    p_run.add_argument("--mute", action="store_true", help="Старт в режиме тишины")
    p_run.add_argument(
        "--dry-run", action="store_true", help="Проверка конфига без микрофона"
    )
    p_run.add_argument(
        "--config", type=str, default="config.yaml", help="Путь к конфигу"
    )

    # ── setup ──
    sub.add_parser("setup", help="Мастер настройки JARVIS")

    # ── test ──
    p_test = sub.add_parser("test", help="Тест модулей (dry-run)")
    p_test.add_argument(
        "-p", "--provider", choices=["ollama", "openai", "openrouter", "anthropic"]
    )
    p_test.add_argument("--preset", type=str, metavar="NAME")
    p_test.add_argument("--config", type=str, default="config.yaml")

    # ── presets ──
    p_pre = sub.add_parser("presets", help="Управление пресетами")
    p_pre.add_argument("--list", action="store_true", help="Список пресетов")
    p_pre.add_argument("--delete", type=str, metavar="NAME", help="Удалить пресет")

    # ── voice ──
    p_voice = sub.add_parser("voice", help="Управление TTS голосами")
    p_voice.add_argument("action", choices=["list", "download"], help="Действие")
    p_voice.add_argument(
        "model", nargs="?", default="", help="Название голоса (для download)"
    )

    # ── dictation ──
    p_dict = sub.add_parser("dictation", help="Режим диктовки")
    p_dict.add_argument(
        "-p",
        "--provider",
        choices=["ollama", "openai", "openrouter", "anthropic"],
        help="LLM провайдер (не исп. в диктовке)",
    )
    p_dict.add_argument(
        "--config", type=str, default="config.yaml", help="Путь к конфигу"
    )
    p_dict.add_argument(
        "--toggle",
        action="store_true",
        help="Старт/стоп по хоткею (повторный вызов останавливает сессию)",
    )
    p_dict.add_argument(
        "--stop", action="store_true", help="Остановить активную диктовку"
    )
    p_dict.add_argument(
        "--status", action="store_true", help="Показать статус диктовки"
    )
    p_dict.add_argument(
        "--setup-shortcut",
        action="store_true",
        help="Установить глобальный хоткей KDE Plasma для диктовки",
    )
    p_dict.add_argument(
        "--shortcut",
        type=str,
        default=None,
        help="Комбинация клавиш для --setup-shortcut (по умолчанию Meta+Alt+D)",
    )

    # ── notes ──
    p_notes = sub.add_parser("notes", help="Заметки: создание и поиск")
    p_notes.add_argument(
        "action",
        choices=["add", "list", "search", "delete"],
        help="Действие: add/list/search/delete",
    )
    p_notes.add_argument(
        "text",
        nargs="?",
        default="",
        help="Текст заметки (add), запрос (search) или ID (delete)",
    )

    # ── screen ──
    p_screen = sub.add_parser("screen", help="Распознавание текста на экране (OCR)")
    p_screen.add_argument(
        "action",
        choices=["read"],
        help="Действие: read — распознать текст на экране",
    )
    p_screen.add_argument(
        "--area", action="store_true", help="Выбрать область экрана вручную"
    )

    # ── update ──
    sub.add_parser("update", help="Проверить новую версию на GitHub Releases")

    # ── telegram ──
    p_tg = sub.add_parser("telegram", help="Запуск Telegram-бота (удалённый доступ)")
    p_tg.add_argument(
        "--config", type=str, default="config.yaml", help="Путь к конфигу"
    )

    # ── doctor ──
    p_doc = sub.add_parser(
        "doctor", help="Диагностика окружения (конфиг, аудио, модели, LLM)"
    )
    p_doc.add_argument(
        "--config", type=str, default="config.yaml", help="Путь к конфигу"
    )

    # ── bugreport ──
    p_bug = sub.add_parser(
        "bugreport", help="Сформировать zip-архив диагностики для отчета об ошибке"
    )
    p_bug.add_argument(
        "--config", type=str, default="config.yaml", help="Путь к конфигу"
    )
    p_bug.add_argument(
        "--output", type=str, default=None, help="Директория для сохранения отчета"
    )

    # ── service ──
    p_svc = sub.add_parser("service", help="Управление systemd-сервисом")
    p_svc.add_argument(
        "action", choices=["install", "remove", "status"], help="Действие"
    )

    args = parser.parse_args()

    # Без команды = run
    if not args.command:
        # Перенаправляем в run
        sys.argv = [sys.argv[0], "run"] + sys.argv[1:]
        args = parser.parse_args()

    # Диспатч
    commands = {
        "run": cmd_run,
        "setup": cmd_setup,
        "test": cmd_test,
        "presets": cmd_presets,
        "voice": cmd_voice,
        "dictation": cmd_dictation,
        "notes": cmd_notes,
        "screen": cmd_screen,
        "doctor": cmd_doctor,
        "bugreport": cmd_bugreport,
        "telegram": cmd_telegram,
        "update": cmd_update,
        "service": cmd_service,
    }

    commands[args.command](args)


if __name__ == "__main__":
    main()

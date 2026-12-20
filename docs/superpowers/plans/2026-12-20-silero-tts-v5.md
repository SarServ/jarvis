# План реализации: Silero-TTS v5, удаление Piper и Vosk

Spec: `docs/superpowers/specs/2026-12-20-silero-tts-v5-design.md`
Ветка: `feat-silero-tts-v5`

## Global Constraints

- Внешние процессы — только через `sanitized_env()`; беш `shell=True`.
- Pydantic `extra="forbid"`: сначала схема, потом запись конфига.
- Не тянуть `torchaudio`/`omegaconf`/`soundfile`: Silero грузим `.pt` +
  `torch.package.PackageImporter`, WAV пишем через `wave`.
- Сохранить интерфейсы `TTSManager.speak(text)`, `TTSWorker`, `_play_audio_file`,
  `cancel_playback`.
- Гейт: `ruff check`, `ruff format --check`, `mypy jarvis/`, pytest (не slow/integration).

## Task 1 — Схема конфига

Файлы: `jarvis/config_schema.py`, `tests/test_config_schema.py`.
- Удалить `VoskConfig`, `PiperConfig`.
- `SileroTTSConfig(model="v5_ru", speaker="baya", sample_rate=48000, jarvis_fx=False, device="cpu")`.
- `STTConfig`: убрать `vosk`; `engine="openai"`; validator `("whisper","openai")`.
- `TTSConfig`: убрать `piper`; добавить `silero`; `engine="silero"`;
  validator `("silero","gtts","speecht5")`.
- Тесты: новые дефолты; `vosk`/`piper` больше не валидны (ожидаем ошибку).

Expected: `pytest tests/test_config_schema.py -q` — green.

## Task 2 — SileroTTS

Файлы: `jarvis/modules/tts.py`, `tests/test_silero_tts.py`.
- Удалить `PiperTTS`, `_auto_detect_piper_lib_path`, Steam-константы.
- `_tensor_to_wav_bytes(tensor, sample_rate)` — tensor→numpy float32→PCM16→`wave`.
- `SileroTTS(config)`: ленивая загрузка `.pt` из `~/.local/share/jarvis/silero/`
  (env `JARVIS_SILERO_DIR`), скачивание при отсутствии; `speak(text, play=True)`;
  `apply_tts(text, speaker, sample_rate)`; уважает `jarvis_fx`.
- `TTSManager.__init__`: ветка `engine=="silero"`; fallback `GTTSFallback` остаётся.
- Тесты: загрузка с mock `PackageImporter`, синтез→валидный WAV, выбор голоса,
  fallback при ошибке.

Expected: `pytest tests/test_silero_tts.py -q` — green.

## Task 3 — Пайплайн STT и диктовка

Файлы: `jarvis/audio_pipeline.py`, `jarvis/modules/dictation.py`.
- Убрать ветку vosk; дефолт `"openai"`; обновить докстринг.
- Диктовка: убрать `_transcribe_vosk`; транскрибация через `stt` (whisper/openai).
- Тесты: обновить `tests/test_audio_pipeline.py`, `tests/test_audio_reconnect.py`.

Expected: соответствующие тесты — green.

## Task 4 — doctor

Файлы: `jarvis/doctor.py`, `tests/test_doctor.py`.
- `_check_stt`: убрать vosk-ветку.
- `_check_tts`: silero (torch, наличие модели, валидность голоса).

Expected: `pytest tests/test_doctor.py -q` — green.

## Task 5 — setup.py и CLI

Файлы: `jarvis/setup.py`, `jarvis/cli.py`, `tests/test_cli.py`.
- `step_models`: скачивание Silero-модели.
- `step_python_deps`: убрать `vosk`.
- `step_stt_config`: меню whisper / OpenAI-сервер.
- Новый `step_tts_config`: silero + выбор голоса.
- `jarvis voice`: список голосов Silero; убрать piper-download.

Expected: `pytest tests/test_cli.py -q` — green.

## Task 6 — Пример конфига и зависимости

Файлы: `config.example.yaml`, `pyproject.toml`, `jarvis/__init__.py`,
`jarvis/prompt_builder.py`.
- `stt.engine: openai`, секцию `stt.vosk` убрать.
- `tts.engine: silero`, секцию `tts.piper` → `tts.silero`.
- Удалить extra `vosk`; убрать `"vosk"` из шумных логгеров; комментарии Piper.

Expected: загрузка `config.example.yaml` через `validate_config` — ok.

## Task 7 — UI

Файлы: `jarvis-ui/src/api/backend.ts`, `jarvis-ui/src/tabs/SettingsTab.tsx`.
- Типы: `tts.silero`, убрать `piper`/`stt.vosk`.
- Настройки: TTS-движки + голоса Silero; убрать vosk из STT.

Expected: `npm run build` — ok (тесты — с обходом Node 26 localStorage).

## Task 8 — Чистка тестов

- Переписать/удалить piper/vosk тесты: `test_tts_invariants_stress.py`,
  `test_speech_control.py`, `test_ui_contracts.py`, `test_audio_modules.py`,
  `test_stt_deps.py`, `conftest.py` фикстуры.

Expected: полный фильтрованный набор — green; `mypy jarvis/` — clean.

## Final

- `ruff check` + `ruff format --check` + `mypy jarvis/` + pytest (не slow/integration).
- Свежий ревьюер по диффу ветки.

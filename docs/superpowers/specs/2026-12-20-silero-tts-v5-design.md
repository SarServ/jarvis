# Дизайн: Silero-TTS v5, удаление Piper и Vosk

Дата: 2026-12-20
Статус: на утверждении
Область: пункт 1 из большого запроса (TTS + чистка STT). Пункты 2–7 — отдельные проекты.

## Намерение и зачем

Озвучка ответов JARVIS должна идти через **Silero TTS v5** — качественный русский
голос с выбором диктора. Проект **личный и некоммерческий** (подтверждено
пользователем), поэтому модель `v5_ru` под лицензией CC BY-NC 4.0 допустима.

Одновременно убираем два устаревших движка:
- **Piper (TTS)** — тяжёлый автопоиск `libpiper`/Steam Proton, внешний бинарь,
  отдельные `onnx`-голоса;
- **Vosk (STT)** — нет wheels для Python 3.13+, а у пользователя STT уже идёт
  через **свой OpenAI-совместимый сервер** (настроен ранее).

## Цели

- Новый TTS-движок `silero` (модель v5, выбор голоса) — движок по умолчанию.
- Выбор голоса в `jarvis setup` и в UI Settings.
- Полное удаление кода Piper и Vosk.
- STT-движок по умолчанию → `openai` (whisper остаётся доступной опцией).
- Обновить `setup.py`, `doctor.py`, `config.example.yaml`, `pyproject.toml`, тесты.

## Non-goals

- Не трогаем `SpeechT5` и `gTTS` (остаются как есть; gTTS — fallback).
- Не трогаем whisper-движок STT (остаётся опцией, но не дефолтом).
- Пункты 2–7 (зависимости Plasma, Spectacle, заметки, экран, MCP, диктовка) —
  отдельные проекты, здесь не рассматриваются.

## Anti-goals (что сделает задачу провалом, даже если «работает»)

- Затянуть `torchaudio`, `omegaconf`, `soundfile` в зависимости.
- Сломать существующий `TTSWorker`/очередь/отмену озвучки.
- Регрессировать контракты UI/`ui_bridge` (валидация конфига, маскирование секретов).

## Ограничения

- `torch 2.16.0+cpu` уже установлен, `torch.package` работает; **`torchaudio`
  сломан** (не грузится `_torchaudio.so`), `omegaconf`/`soundfile` отсутствуют.
  ⇒ путь через `torch.hub` (нужен torchaudio+omegaconf) недоступен.
- Python 3.14; конфиг валидируется pydantic с `extra="forbid"` — любое новое поле
  надо сперва добавить в схему, иначе запись конфига упадёт.
- `ui_bridge._set_config_value` валидирует через `validate_config` **до** записи и
  маскирует ключи вида `api_key`/`token`/`secret`/`password`.
- Внешние команды — только через `sanitized_env()`; без `shell=True`.
- Vosk — опциональный extra `.[vosk]` в `pyproject.toml`; удаляем.

## Варианты загрузки Silero (шаг «как делать»)

- **A. Прямой `.pt` + `torch.package.PackageImporter` (выбран).**
  Модель качается как `https://models.silero.ai/models/tts/ru/{model}.pt`, грузится
  `torch.package.PackageImporter(path).load_pickle("tts_models","model")`. Нужен
  только `torch`. Офлайн после первой загрузки, полный контроль над кэшем.
  Минус: свой код скачивания/проверки/кэша.
- **B. `torch.hub`** — проще кодом, но требует `torchaudio`+`omegaconf`, а
  `torchaudio` в этом окружении сломан. Отклонён.

## Что уже решено пользователем

- Вариант **A**.
- Личный некоммерческий проект (CC BY-NC для `v5_ru` допустима).
- STT идёт через OpenAI-совместимый сервер ⇒ дефолтный движок STT — `openai`.
- KDE Plasma-only (влияет на другие пункты, не на этот).
- Порядок работ: 1 → 2–3 → 7 → 4 → 5 → 6.

## Мои решения (проверяются при чтении)

- Модель по умолчанию `v5_ru`; голос по умолчанию `baya`; `sample_rate` 48000.
- Кэш моделей: `~/.local/share/jarvis/silero/` (overrideenv `JARVIS_SILERO_DIR`).
- Скачивание — в `jarvis setup` и лениво при первом `speak()` (как SpeechT5),
  с прогресс-сообщением.
- WAV пишем встроенным `wave` (звук — torch tensor → numpy float32 → PCM16),
  без `soundfile`.
- Проигрывание — через существующий `_play_audio_file` (mpv/ffplay/…).
- Оставляем `gtts` и `speecht5`; TTS-валидатор → `("silero","gtts","speecht5")`.
- `jarvis voice` перепрофилируем: список голосов Silero вместо piper-voices;
  скачивание голосов piper убираем.
- `jarvis_fx` (ffmpeg DSP) переносим в Silero-конфиг (`tts.silero.jarvis_fx`).

## Изменения схемы конфига (`jarvis/config_schema.py`)

- Новый `SileroConfig(BaseModel)`: `model: str = "v5_ru"`, `speaker: str = "baya"`,
  `sample_rate: int = 48000`, `jarvis_fx: bool = False`, `device: str = "cpu"`.
- `TTSConfig`: убрать поле `piper`, добавить `silero`; `engine: str = "silero"`;
  валидатор → `("silero","gtts","speecht5")`.
- `STTConfig`: убрать поле `vosk` и класс `VoskConfig`; `engine: str = "openai"`;
  валидатор → `("whisper","openai")`.

## Изменения кода

- `jarvis/modules/tts.py`: удалить `PiperTTS` и `_auto_detect_piper_lib_path`
  (и Steam-константы); добавить `SileroTTS` (ленивая загрузка + синтез + play).
  `TTSManager.__init__` — ветка `engine == "silero"`. `GTTSFallback`/`SpeechT5TTS`/
  `TTSWorker` не меняются.
- `jarvis/audio_pipeline.py`: убрать ветку vosk и дефолт `"vosk"` → `"openai"`;
  обновить докстринг.
- `jarvis/modules/dictation.py`: убрать `_transcribe_vosk`; транскрибация через
  метод самого `stt` (обобщить на whisper/openai).
- `jarvis/doctor.py`: `_check_stt` — убрать ветку vosk; `_check_tts` — заменить
  проверку piper на silero (наличие `torch`, закэширована ли модель, валиден ли
  голос).
- `jarvis/setup.py`: `step_models` → скачивание модели Silero (вместо vosk/piper);
  `step_python_deps` — убрать `vosk`, оставить `torch`; `step_stt_config` — меню
  (whisper / свой OpenAI-сервер), без Vosk; новый `step_tts_config` (движок silero
  + выбор голоса).
- `jarvis/cli.py`: `jarvis voice` — список голосов Silero; убрать piper-voices
  download/URL.
- `jarvis/__init__.py`: убрать `"vosk"` из списка шумных логгеров.
- `jarvis/prompt_builder.py`: заменить упоминания «Piper» в комментариях.
- `config.example.yaml`: секцию `stt.vosk` убрать, `stt.engine: openai`; секцию
  `tts.piper` заменить на `tts.silero`, `tts.engine: silero`.
- `pyproject.toml`: удалить extra `vosk`.

## UI (`jarvis-ui/`)

- `src/api/backend.ts`: в типе `tts` убрать `piper`, добавить
  `silero{model,speaker,sample_rate,jarvis_fx}`; в типе `stt` убрать `vosk`.
- `src/tabs/SettingsTab.tsx`: список TTS-движков `silero/gtts/speecht5` +
  выпадающий список голосов Silero; из списка STT-движков убрать `vosk`.

## Тесты

- Удалить/переписать piper- и vosk-тесты (`test_tts_invariants_stress.py`,
  `test_speech_control.py`, `test_ui_contracts.py`, `test_audio_modules.py`,
  `test_audio_pipeline.py::test_start_vosk_*`, `test_stt_deps.py`,
  `test_audio_reconnect.py` (VoskSTT), `conftest.py` фикстуры).
- Новые: `test_silero_tts.py` (синтез из tensor → wav, выбор голоса, кэш/скачивание
  с mock, fallback на gTTS), обновления схемы и doctor.

## Остаётся на усмотрение реализатора

- Точная сигнатура/структура `SileroTTS.speak` (совместимость с `TTSWorker`).
- Формат прогресса скачивания и поведение при отсутствии сети.
- Как обобщить диктовку на `stt`-метод без потери текущего streaming-поведения.

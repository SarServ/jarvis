#!/usr/bin/env python3
"""
Text-to-Speech module using Silero TTS v5
Синтез речи (офлайн, выбор голоса)
"""

import logging
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Optional

from jarvis._env import sanitized_env

logger = logging.getLogger(__name__)

# Strip thinking blocks (<think>...</think>, <thought>...</thought>, <reasoning>...</reasoning>) robustly across all TTS layers
_THINK_TAG_NAMES = "think|thought|reasoning"
_PAIRED_THINK_RE = re.compile(
    r"<\s*("
    + _THINK_TAG_NAMES
    + r")(?:\s[^>]*)?>(?:(?!<\s*(?:"
    + _THINK_TAG_NAMES
    + r")).)*?<\s*/\s*\1\s*>",
    re.DOTALL | re.IGNORECASE,
)
_THINK_TAG_RE = _PAIRED_THINK_RE
_THINK_STRIP_RE = _PAIRED_THINK_RE
_UNCLOSED_THINK_RE = re.compile(
    r"<\s*(?:" + _THINK_TAG_NAMES + r")(?:\s[^>]*)?>.*$", re.DOTALL | re.IGNORECASE
)
_ORPHAN_THINK_CLOSE_RE = re.compile(
    r"<\s*/\s*(?:" + _THINK_TAG_NAMES + r")\s*>", re.IGNORECASE
)


def _strip_thinking(text: str) -> str:
    """Robust defense-in-depth: strip all <think>...</think> tags and orphaned closing tags."""
    if not text:
        return ""
    prev = None
    cleaned = text
    while cleaned != prev:
        prev = cleaned
        cleaned = _PAIRED_THINK_RE.sub("", cleaned)
    prev = None
    while cleaned != prev:
        prev = cleaned
        cleaned = _UNCLOSED_THINK_RE.sub("", cleaned)
        cleaned = _ORPHAN_THINK_CLOSE_RE.sub("", cleaned)
    return cleaned.strip()


# ── Воспроизведение с поддержкой отмены ──────────────────────────────
# Плееры регистрируются в реестре, а cancel_playback() глушит активный
# процесс и запрещает запуск следующего плеера из цепочки fallback'а.

_active_players: set = set()
_active_players_lock = threading.Lock()
_cancel_event = threading.Event()


def _player_commands(path: str) -> list:
    ext = Path(path).suffix.lower()
    if ext != ".wav":
        # aplay и paplay работают ТОЛЬКО с несжатым PCM WAV.
        # Любые сжатые форматы (mp3, ogg, opus, m4a, aac, flac) они воспроизводят
        # как сырой PCM-шум/шипение. Для сжатых форматов используем плееры с кодеками.
        return [
            ["mpv", "--no-config", "--no-video", "--really-quiet", path],
            ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", path],
            ["mpg123", "-q", path],
            ["afplay", path],
        ]
    return [
        ["mpv", "--no-config", "--no-video", "--really-quiet", path],
        ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", path],
        ["aplay", path],
        ["paplay", path],
        ["afplay", path],
    ]


def apply_jarvis_audio_fx(wav_path: Path | str) -> Path:
    """Apply Marvel JARVIS intercom acoustic DSP filter chain to audio file.

    DSP filter chain:
      - highpass=f=130: Cuts sub-bass rumble
      - equalizer=f=3000:width_type=h:width=1500:g=4.5: High-mid presence boost (voice clarity)
      - acompressor=threshold=-16dB:ratio=3.5:attack=10:release=120: Punchy intercom dynamics
      - aecho=0.8:0.65:24:0.18: Subtle short metallic early reflections
      - lowpass=f=7500: Smooths top-end harshness
    """
    input_p = Path(wav_path)
    if not input_p.exists():
        return input_p

    if not shutil.which("ffmpeg"):
        return input_p

    output_p = input_p.with_name(f"{input_p.stem}_fx{input_p.suffix}")
    filter_chain = (
        "highpass=f=130,"
        "equalizer=f=3000:width_type=h:width=1500:g=4.5,"
        "acompressor=threshold=-16dB:ratio=3.5:attack=10:release=120,"
        "aecho=0.8:0.65:24:0.18,"
        "lowpass=f=7500"
    )
    try:
        res = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(input_p),
                "-af",
                filter_chain,
                str(output_p),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            env=sanitized_env(),
        )
        if res.returncode == 0 and output_p.exists() and output_p.stat().st_size > 0:
            return output_p
    except Exception as e:
        logger.debug("apply_jarvis_audio_fx fallback: %s", e)

    return input_p


def _stop_proc(proc, grace: float = 1.0) -> None:
    """terminate → пауза → kill (идемпотентно)."""
    try:
        if proc.poll() is not None:
            return
        proc.terminate()
        proc.wait(timeout=grace)
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=grace)
        except Exception:
            pass


def cancel_playback() -> int:
    """Глушит текущее воспроизведение TTS (все активные плееры).

    Вызывается из TTSWorker.cancel(); идемпотентно и потокобезопасно.
    Returns:
        Сколько активных процессов плеера было завершено.
    """
    _cancel_event.set()
    with _active_players_lock:
        procs = list(_active_players)
    for p in procs:
        _stop_proc(p)
    return len(procs)


def _reset_playback_cancel() -> None:
    """Снимает флаг отмены перед началом новой фразы."""
    _cancel_event.clear()


def _play_audio_file(audio_file, timeout: float = 30.0) -> bool:
    """Проигрывает аудиофайл первым доступным плеером.

    В отличие от старой версии на ``subprocess.run`` процесс поллится:
    по событию отмены (_cancel_event) плеер глушится немедленно и цепочка
    fallback-плееров НЕ продолжается.
    """
    path = str(audio_file)
    for cmd in _player_commands(path):
        if _cancel_event.is_set():
            return False
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=sanitized_env(),
            )
        except FileNotFoundError:
            continue
        except OSError as e:
            logger.warning(f"⚠️ Плеер {cmd[0]} не запустился: {e}")
            continue

        with _active_players_lock:
            _active_players.add(proc)
        try:
            deadline = time.monotonic() + timeout
            while proc.poll() is None:
                if _cancel_event.is_set():
                    _stop_proc(proc)
                    return False
                if time.monotonic() > deadline:
                    logger.warning(f"⚠️ Таймаут плеера {cmd[0]}, пробую следующий")
                    _stop_proc(proc)
                    break
                time.sleep(0.05)
            else:
                if proc.returncode == 0:
                    return True
                # mpv возвращает 3 («Some errors happened»), когда звук уже
                # проигран, но что-то пошло не так (например, конфликт MPRIS
                # из-за пользовательского mpv.conf). Считать это успехом,
                # иначе следующий плеер проиграет файл ВТОРОЙ раз.
                if cmd[0] == "mpv" and proc.returncode == 3:
                    logger.warning(
                        "⚠️ mpv вернул код 3 (звук проигран) — пропускаю fallback"
                    )
                    return True
                logger.debug(f"Плеер {cmd[0]} вернул код {proc.returncode}")
        finally:
            with _active_players_lock:
                _active_players.discard(proc)

    # Если прямой плеер для сжатого формата (mp3/ogg/opus/...) не найден, но есть ffmpeg и (aplay/paplay),
    # конвертируем во временный WAV и проигрываем через aplay/paplay без шума.
    ext = Path(path).suffix.lower()
    if ext != ".wav" and not _cancel_event.is_set():
        if shutil.which("ffmpeg") and (shutil.which("aplay") or shutil.which("paplay")):
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as wav_tmp:
                wav_path = wav_tmp.name
            try:
                conv = subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-loglevel",
                        "quiet",
                        "-i",
                        path,
                        "-f",
                        "wav",
                        wav_path,
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=sanitized_env(),
                    timeout=10.0,
                )
                if conv.returncode == 0:
                    return _play_audio_file(wav_path, timeout=timeout)
            except Exception as e:
                logger.debug(f"Конвертация ffmpeg в wav не удалась: {e}")
            finally:
                try:
                    os.unlink(wav_path)
                except OSError:
                    pass

    logger.error("❌ Не найден аудио плеер (mpv/ffplay/aplay/paplay)")
    return False


class SileroTTS:
    """Silero TTS v5 — русский синтез речи с выбором голоса.

    Модель грузится напрямую из ``.pt`` через ``torch.package`` (без
    ``torch.hub``, т.к. hub-путь требует torchaudio/omegaconf). Первое
    обращение скачивает модель в локальный кэш. Синтез — офлайн.
    """

    # Голоса моделей v5 (v5_ru, v5_2_ru … v5_6_ru)
    VOICES = ("aidar", "baya", "kseniya", "xenia", "eugene")
    MODEL_BASE_URL = "https://models.silero.ai/models/tts/ru"

    def __init__(
        self,
        model: str = "v5_ru",
        speaker: str = "baya",
        sample_rate: int = 48000,
        device: str = "cpu",
        jarvis_fx: bool = False,
        cache_dir: Optional[str] = None,
    ):
        """
        Args:
            model: Идентификатор модели Silero (v5_ru, v5_2_ru … v5_6_ru)
            speaker: Голос (aidar/baya/kseniya/xenia/eugene)
            sample_rate: Частота дискретизации (8000/24000/48000)
            device: cpu/cuda
            jarvis_fx: Акустический фильтр-интерком (Marvel FX)
            cache_dir: Каталог кэша моделей (по умолчанию
                ~/.local/share/jarvis/silero или $JARVIS_SILERO_DIR)
        """
        self.model_name = model
        self.speaker = speaker
        self.sample_rate = sample_rate
        self.device = device
        self.jarvis_fx = jarvis_fx
        default_cache = Path(
            os.environ.get("JARVIS_SILERO_DIR")
            or (Path.home() / ".local/share/jarvis/silero")
        )
        self.cache_dir = Path(cache_dir) if cache_dir else default_cache
        self._model = None
        logger.info(
            f"🎙️ Silero TTS v5 зарегистрирован (lazy load): "
            f"model={model} speaker={speaker}"
        )

    def _model_path(self) -> Path:
        return self.cache_dir / f"{self.model_name}.pt"

    def _ensure_model(self) -> Path:
        """Возвращает путь к .pt, скачивая его при отсутствии."""
        path = self._model_path()
        if path.exists():
            return path
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        url = f"{self.MODEL_BASE_URL}/{self.model_name}.pt"
        logger.info(f"⏳ Скачивание модели Silero {self.model_name}…")
        print(
            f"🎙️ Скачиваю модель Silero {self.model_name}… подождите, сэр.",
            flush=True,
        )
        import requests

        tmp = path.with_suffix(".pt.part")
        try:
            with requests.get(url, stream=True, timeout=120) as resp:
                resp.raise_for_status()
                with open(tmp, "wb") as fh:
                    for chunk in resp.iter_content(chunk_size=1 << 20):
                        if chunk:
                            fh.write(chunk)
            tmp.replace(path)
        finally:
            if tmp.exists() and not path.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        logger.info(f"✅ Модель Silero сохранена: {path}")
        return path

    def _load_model(self):
        """Lazy-загрузка .pt через torch.package."""
        if self._model is not None:
            return
        import torch

        model_path = self._ensure_model()
        logger.info(f"⏳ Загрузка Silero TTS ({self.model_name})…")
        importer = torch.package.PackageImporter(str(model_path))
        model = importer.load_pickle("tts_models", "model")
        model.to(torch.device(self.device))
        self._model = model
        logger.info("✅ Silero TTS готов")

    def _synthesize(self, text: str):
        """Синтез текста в numpy float32 массив."""
        import torch

        self._load_model()
        assert self._model is not None
        audio = self._model.apply_tts(
            text=text, speaker=self.speaker, sample_rate=self.sample_rate
        )
        if isinstance(audio, torch.Tensor):
            audio = audio.cpu().numpy()
        return audio

    def _write_wav(self, wav_file: Path, audio) -> None:
        """Запись numpy float32 [-1,1] в 16-битный mono WAV."""
        import wave

        import numpy as np

        samples = np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0)
        pcm = (samples * 32767.0).astype("<i2")
        with wave.open(str(wav_file), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(pcm.tobytes())

    def speak(
        self,
        text: str,
        output_file: Optional[str] = None,
        play: bool = True,
    ) -> bool:
        """Синтезирует (и по умолчанию воспроизводит) речь.

        Args:
            text: Текст для озвучки
            output_file: Путь для сохранения WAV (None → временный файл)
            play: Воспроизвести сразу

        Returns:
            True если успешно
        """
        text = _strip_thinking(text)
        if not text:
            return False

        try:
            audio = self._synthesize(text)
        except Exception as e:
            logger.error(f"❌ Ошибка Silero TTS: {e}")
            return False

        wav_file: Optional[Path] = None
        try:
            if output_file:
                wav_file = Path(output_file)
            else:
                temp_dir = Path("/tmp/jarvis")
                temp_dir.mkdir(parents=True, exist_ok=True)
                tmp = tempfile.NamedTemporaryFile(
                    suffix=".wav", delete=False, dir=temp_dir
                )
                wav_file = Path(tmp.name)
                tmp.close()

            self._write_wav(wav_file, audio)

            if play:
                self._play_audio(wav_file)
            return True
        except Exception as e:
            logger.error(f"❌ Ошибка Silero TTS: {e}")
            return False
        finally:
            if not output_file and wav_file is not None:
                try:
                    wav_file.unlink()
                except OSError:
                    pass

    def _play_audio(self, audio_file: Path) -> None:
        """Воспроизводит WAV (опционально с JARVIS FX), с поддержкой отмены."""
        if getattr(self, "jarvis_fx", False):
            fx_file = apply_jarvis_audio_fx(audio_file)
            _play_audio_file(fx_file)
            if fx_file != audio_file:
                try:
                    fx_file.unlink()
                except OSError:
                    pass
        else:
            _play_audio_file(audio_file)


class GTTSFallback:
    """Fallback на Google TTS если основной движок не работает"""

    def __init__(self, lang: str = "ru", slow: bool = False):
        self.lang = lang
        self.slow = slow

        try:
            from gtts import gTTS

            self.gTTS = gTTS
            logger.info("✅ gTTS доступен как fallback")
        except ImportError:
            logger.warning("⚠️ gTTS не установлен")
            self.gTTS = None

    def speak(self, text: str, play: bool = True) -> bool:
        """Синтезирует речь через Google TTS"""
        text = _strip_thinking(text)
        if not self.gTTS or not text:
            return False

        # Создаём директорию если не существует
        temp_dir = Path("/tmp/jarvis")
        temp_dir.mkdir(parents=True, exist_ok=True)

        temp_file = tempfile.NamedTemporaryFile(
            suffix=".mp3",
            delete=False,
            dir=temp_dir,
        )
        temp_path = Path(temp_file.name)
        temp_file.close()

        # P17: cleanup в finally — раньше leak случался при двух сценариях:
        # (1) play=False (см. старую реализацию) — cleanup был внутри
        #     if play и не вызывался,
        # (2) исключение в gTTS.save / mpv — cleanup пропускался по обычному
        #     потоку и обрывался except'ом.
        try:
            tts = self.gTTS(text=text, lang=self.lang, slow=self.slow)
            tts.save(str(temp_path))

            if play and not _play_audio_file(temp_path):
                return False

            return True

        except Exception as e:
            logger.error(f"❌ Ошибка gTTS: {e}")
            return False
        finally:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass


class SpeechT5TTS:
    """SpeechT5 TTS (голос Джарвиса из фильма) — lazy loading"""

    def __init__(
        self,
        model_name: str = "aaryansr/speecht5_tts_jarvis",
        vocoder_path: Optional[str] = None,
        device: Optional[str] = None,
        speaker_id: int = 0,
    ):
        """
        Args:
            model_name: HuggingFace модель или локальный путь
            vocoder_path: Локальный путь к HiFi-GAN (если None, качает с HF)
            device: cpu/cuda (auto-detect если None)
            speaker_id: ID speaker embedding
        """
        self.model_name = model_name
        self.vocoder_path_param = vocoder_path
        self.speaker_id = speaker_id
        self.device = device or "cpu"
        self.logger = logging.getLogger(__name__)

        # Lazy: модели загружаются при первом speak()
        self._model = None
        self._processor = None
        self._vocoder = None
        self._speaker_embeddings = None

        self.logger.info(f"🎙️ SpeechT5 зарегистрирован (lazy load): {model_name}")

    def _load_models(self):
        """Lazy loading моделей — вызывается при первом speak()"""
        # P16: предупреждаем пользователя ДО блокирующего скачивания.
        # Без этого UX выглядит как «ассистент завис» на 30+ секунд
        # при первом обращении (модели весят ~500MB).
        self.logger.info(
            "🎙️ Загрузка SpeechT5 (~500MB)... первый запуск может занять минуту, "
            "после кеша HuggingFace будет мгновенно."
        )
        print("🎙️ Загружаю SpeechT5 (~500MB)... подождите, сэр.", flush=True)

        try:
            import torch
            from transformers import (
                SpeechT5Processor,
                SpeechT5ForTextToSpeech,
                SpeechT5HifiGan,
            )
        except ImportError:
            raise ImportError("Установи: pip install transformers torch soundfile")

        self.logger.info(f"🎙️ Загрузка модели {self.model_name}...")
        self._processor = SpeechT5Processor.from_pretrained(self.model_name)
        self._model = SpeechT5ForTextToSpeech.from_pretrained(
            self.model_name, torch_dtype=torch.float32
        ).to(self.device)

        vocoder_path = self.vocoder_path_param or "microsoft/speecht5_hifigan"
        self.logger.info(f"🎙️ Загрузка HiFi-GAN vocoder: {vocoder_path}")
        self._vocoder = SpeechT5HifiGan.from_pretrained(
            vocoder_path, torch_dtype=torch.float32
        ).to(self.device)

        self._speaker_embeddings = torch.zeros((1, 512)).to(self.device)
        self.logger.info(f"✅ SpeechT5 готов ({self.device})")

    def speak(self, text: str, play: bool = True) -> bool:
        """Синтезирует речь голосом Джарвиса (lazy load при первом вызове)"""
        text = _strip_thinking(text)
        if not text:
            return False

        # Lazy loading
        if self._model is None or self._processor is None or self._vocoder is None:
            self._load_models()
        assert self._model is not None
        assert self._processor is not None and self._vocoder is not None

        try:
            import torch
            import soundfile as sf
            import tempfile
            from pathlib import Path

            inputs = self._processor(text=text, return_tensors="pt").to(self.device)
            speech = self._model.generate_speech(
                inputs["input_ids"], self._speaker_embeddings, vocoder=self._vocoder
            )

            if isinstance(speech, torch.Tensor):
                speech = speech.cpu().numpy()

            # Сохраняем и играем
            temp_dir = Path("/tmp/jarvis")
            temp_dir.mkdir(parents=True, exist_ok=True)

            tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False, dir=temp_dir)
            try:
                sf.write(tmp.name, speech, samplerate=16000)
                tmp.close()

                if play:
                    _play_audio_file(tmp.name)
                return True
            finally:
                Path(tmp.name).unlink(missing_ok=True)

        except Exception as e:
            self.logger.error(f"❌ SpeechT5: {e}")
            return False


class TTSManager:
    """Менеджер TTS с автоматическим fallback"""

    def __init__(self, config: dict):
        """
        Args:
            config: Словарь с настройками из config.yaml['tts']
        """
        self.engine = config.get("engine", "silero")
        self.primary: SileroTTS | SpeechT5TTS | None = None
        self.fallback: GTTSFallback | None = None

        # Инициализируем основной движок
        if self.engine == "silero":
            try:
                silero_config = config.get("silero", {})
                self.primary = SileroTTS(
                    model=silero_config.get("model", "v5_ru"),
                    speaker=silero_config.get("speaker", "baya"),
                    sample_rate=silero_config.get("sample_rate", 48000),
                    device=silero_config.get("device", "cpu"),
                    jarvis_fx=silero_config.get("jarvis_fx", False),
                )
                logger.info("✅ Основной TTS: Silero v5")
            except Exception as e:
                logger.error(f"❌ Ошибка инициализации Silero: {e}")

        elif self.engine == "speecht5":
            try:
                st5_config = config.get("speecht5", {})
                self.primary = SpeechT5TTS(
                    model_name=st5_config.get("model", "aaryansr/speecht5_tts_jarvis"),
                    vocoder_path=st5_config.get("vocoder_path"),
                    device=st5_config.get("device"),
                    speaker_id=st5_config.get("speaker_id", 0),
                )
                logger.info("✅ Основной TTS: SpeechT5 (голос Джарвиса)")
            except Exception as e:
                logger.error(f"❌ Ошибка инициализации SpeechT5: {e}")

        # Инициализируем fallback
        try:
            gtts_config = config.get("gtts", {})
            self.fallback = GTTSFallback(
                lang=gtts_config.get("lang", "ru"), slow=gtts_config.get("slow", False)
            )
            logger.info("✅ Fallback TTS: gTTS")
        except Exception as e:
            logger.warning(f"⚠️ Fallback TTS недоступен: {e}")

    def speak(self, text: str) -> bool:
        """
        Озвучивает текст (пробует primary, потом fallback)

        Args:
            text: Текст для озвучки

        Returns:
            True если успешно
        """
        cleaned = _strip_thinking(text)
        if not cleaned:
            return False

        # Пробуем основной
        if self.primary:
            try:
                if self.primary.speak(cleaned):
                    return True
            except Exception as e:
                logger.warning(f"⚠️ Основной TTS не сработал: {e}")

        # Пробуем fallback
        if self.fallback:
            try:
                return self.fallback.speak(cleaned)
            except Exception as e:
                logger.error(f"❌ Fallback TTS не сработал: {e}")

        logger.error("❌ Все TTS движки недоступны")
        return False


class TTSWorker:
    """Фоновый поток озвучки: FIFO-очередь фраз + мгновенная отмена.

    Зачем: движки синхронные (subprocess до конца файла), поэтому
    reminder-поток мог наложиться на main-loop TTS, а «тихо» не глушало
    уже играющую фразу. Worker сериализует фразы и умеет убивать текущий
    плеер (cancel() через cancel_playback()).

    Обратная совместимость: ``tts=None`` разрешён — все методы no-op.
    """

    def __init__(self, tts=None):
        """
        Args:
            tts: Движок с методом speak(text) -> bool (обычно TTSManager)
        """
        self.tts = tts
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._stopped = False
        self._busy = False
        self._lock = threading.Lock()
        self._thread = threading.Thread(
            target=self._run, name="jarvis-tts-worker", daemon=True
        )
        self._thread.start()

    @property
    def busy(self) -> bool:
        """True пока проигрывается очередная фраза."""
        with self._lock:
            return self._busy

    @property
    def pending(self) -> int:
        """Сколько фраз ждёт в очереди."""
        return self._queue.qsize()

    def speak(self, text: str) -> bool:
        """Ставит фразу в очередь (не блокирует).

        Returns:
            True если фраза поставлена в очередь.
        """
        if self.tts is None or not text:
            return False
        if self._stopped:
            logger.debug("🔇 TTSWorker остановлен — фраза пропущена")
            return False
        cleaned = _strip_thinking(text)
        if not cleaned:
            return False
        self._queue.put(cleaned)
        return True

    def cancel(self) -> int:
        """Чистит очередь и глушит текущий плеер («тихо»).

        Returns:
            Сколько фраз было выброшено из очереди.
        """
        dropped = self._drain_queue()
        cancel_playback()
        # Повторный дренаж: между первым дренажом и глушением плеера
        # продюсер мог успеть поставить ещё фразу.
        dropped += self._drain_queue()
        return dropped

    def wait_idle(self, timeout: Optional[float] = None) -> bool:
        """Блокирует, пока очередь не опустеет и текущая фраза не доиграет.

        Нужен, чтобы распознавание не стартовало поверх собственного голоса.

        Returns:
            True если worker простаивает, False по таймауту.
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            with self._lock:
                if not self._busy and self._queue.empty():
                    return True
            if deadline is not None and time.monotonic() >= deadline:
                return False
            time.sleep(0.02)

    def close(self, timeout: float = 10.0) -> None:
        """Останавливает поток. Уже поставленные фразы доиграют (в пределах
        timeout), новые speak() отклоняются."""
        if self._stopped:
            return
        self._stopped = True
        if self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def _drain_queue(self) -> int:
        dropped = 0
        while True:
            try:
                self._queue.get_nowait()
                dropped += 1
            except queue.Empty:
                break
        return dropped

    def _run(self):
        while True:
            try:
                text = self._queue.get(timeout=0.1)
            except queue.Empty:
                if self._stopped:
                    break
                continue

            with self._lock:
                self._busy = True
            _reset_playback_cancel()
            try:
                if self.tts is not None and text.strip():
                    self.tts.speak(text)
            except Exception as e:
                logger.error(f"❌ TTS worker: {e}")
            finally:
                with self._lock:
                    self._busy = False

            # После close() доигрываем уже поставленные фразы и выходим.
            if self._stopped and self._queue.empty():
                break

#!/usr/bin/env python3
"""
Pydantic-модели для валидации конфигурации JARVIS.
"""

import logging
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

logger = logging.getLogger(__name__)

# Секции, удалённые из JARVIS (Vosk, Piper). Старые конфиги их ещё содержат;
# при загрузке они молча вырезаются, чтобы GUI (extra="forbid") не падал.
OBSOLETE_SECTIONS = {"stt": ("vosk",), "tts": ("piper",)}


class AudioMicrophoneConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    device_name: Optional[str] = "default"
    sample_rate: int = 48000


class AudioOutputConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    device_name: Optional[str] = None
    sample_rate: int = 48000


class AudioConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    microphone: AudioMicrophoneConfig = Field(default_factory=AudioMicrophoneConfig)
    output: AudioOutputConfig = Field(default_factory=AudioOutputConfig)


class WhisperConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    model_path: Optional[str] = None
    model_size: str = "base"
    # Интервал промежуточных гипотез (мс); 0 = выключить
    partial_interval_ms: int = Field(default=1000, ge=0)
    initial_prompt: Optional[str] = None
    # Round 8: anti-hallucination декода (см. WhisperSTT.DEFAULT_*)
    temperature: float = 0.0
    no_speech_threshold: float = 0.6
    hallucination_silence_threshold: float = 2.0


class OpenAISTTConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    # Любой сервер формата OpenAI: whisper.cpp server, faster-whisper-server,
    # LM Studio, vLLM, OpenAI и т.п. POST {base_url}/audio/transcriptions
    base_url: str = "http://127.0.0.1:8081/v1"
    api_key: Optional[str] = None  # None/пусто = без авторизации
    model: str = "whisper-1"
    language: str = "ru"
    # Интервал промежуточных гипотез (мс); 0 = выключить
    partial_interval_ms: int = Field(default=1000, ge=0)
    timeout: int = 60


class STTConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    engine: str = "openai"
    sample_rate: int = 16000
    whisper: WhisperConfig = Field(default_factory=WhisperConfig)
    openai: OpenAISTTConfig = Field(default_factory=OpenAISTTConfig)
    wake_word: str = "джарвис"
    wake_word_alternatives: list = ["жарвис", "джервис", "jarvis"]
    phrase_time_limit: int = 10
    multi_turn_timeout: int = 10
    wake_mode: str = "classic"
    continuous: bool = False
    # Секунд тишины для завершения фразы; None → дефолт движка
    # (whisper/openai 1.0)
    silence_threshold: Optional[float] = None

    @field_validator("engine")
    @classmethod
    def validate_engine(cls, v: str) -> str:
        allowed = ("whisper", "openai")
        if v not in allowed:
            raise ValueError(f"STT engine must be one of {allowed}, got '{v}'")
        return v

    @field_validator("wake_mode")
    @classmethod
    def validate_wake_mode(cls, v: str) -> str:
        allowed = ("classic", "vad")
        if v not in allowed:
            raise ValueError(f"wake_mode must be one of {allowed}, got '{v}'")
        return v

    @field_validator("silence_threshold")
    @classmethod
    def validate_silence_threshold(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and v <= 0:
            raise ValueError("silence_threshold must be a positive number of seconds")
        return v


class SileroVADConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    model_path: str = "auto"
    threshold: float = 0.5


class VADConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    enabled: bool = True
    engine: str = "silero"
    silero: SileroVADConfig = Field(default_factory=SileroVADConfig)


class SileroConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    # Silero TTS v5: модель грузится напрямую из .pt (torch.package),
    # без torch.hub/torchaudio. Валидные голоса: aidar/baya/kseniya/xenia/eugene.
    model: str = "v5_ru"
    speaker: str = "baya"
    sample_rate: int = 48000
    device: str = "cpu"
    jarvis_fx: bool = False


class GTTSConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    lang: str = "ru"
    slow: bool = False


class SpeechT5Config(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    model: Optional[str] = None
    vocoder_path: Optional[str] = None
    device: str = "cpu"
    speaker_id: int = 0


class TTSConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    engine: str = "silero"
    silero: SileroConfig = Field(default_factory=SileroConfig)
    gtts: GTTSConfig = Field(default_factory=GTTSConfig)
    speecht5: SpeechT5Config = Field(default_factory=SpeechT5Config)

    @field_validator("engine")
    @classmethod
    def validate_engine(cls, v: str) -> str:
        allowed = ("silero", "gtts", "speecht5")
        if v not in allowed:
            raise ValueError(f"TTS engine must be one of {allowed}, got '{v}'")
        return v


class OpenRouterConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    api_key: Optional[str] = None
    model: str = "anthropic/claude-3.5-sonnet"
    temperature: float = 0.7
    timeout: int = 30


class OllamaConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    base_url: str = "http://localhost:11434"
    model: str = "qwen2.5:3b"
    temperature: float = 0.7
    # 120с: локальная модель грузится с диска, не-стриминг /api/chat
    # молчит до конца генерации
    timeout: int = 120


class OpenAIConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    api_key: Optional[str] = None
    base_url: Optional[str] = None  # None → api.openai.com
    model: str = "gpt-4o-mini"
    temperature: float = 0.7
    max_tokens: int = 1024
    timeout: int = 30


class AnthropicConfig(BaseModel):
    model_config = ConfigDict(
        extra="forbid"
    )  # опечатка в ключе должна падать валидацией, а не молча игнорироваться
    api_key: Optional[str] = None
    base_url: Optional[str] = None  # None → api.anthropic.com
    model: str = "claude-3-5-sonnet-20241022"
    temperature: float = 0.7
    max_tokens: int = 1024
    timeout: int = 30


class LLMConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    provider: str = "ollama"
    ollama: OllamaConfig = Field(default_factory=OllamaConfig)
    openai: OpenAIConfig = Field(default_factory=OpenAIConfig)
    anthropic: AnthropicConfig = Field(default_factory=AnthropicConfig)
    openrouter: OpenRouterConfig = Field(default_factory=OpenRouterConfig)
    # Agent loop options — see jarvis.response_pipeline
    agent_enabled: bool = False
    agent_max_iterations: int = 5
    agent_approval_mode: str = "auto"
    # Network tools policy (web_search, read_webpage) — disabled by default
    agent_network_tools_enabled: bool = False
    network_tools_enabled: Optional[bool] = None
    # Filesystem sandbox for agent read/write tools (PR-FS-1).
    # Empty = project cwd only (secure default, mirrors network default-false).
    agent_read_roots: List[str] = Field(default_factory=list)
    agent_write_roots: List[str] = Field(default_factory=list)
    # Prefix nudge for small Ollama models (see jarvis.prompt_builder)
    agent_query_prefix_enabled: bool = False
    # Секция про инструменты, дописывается к system_prompt при agent_enabled
    # (compose_system_prompt в ResponsePipeline.start)
    system_prompt_tools: Optional[str] = None
    max_history: int = 20
    system_prompt: Optional[str] = None
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None
    max_retries: int = 3
    retry_base_delay: float = 1.0
    retry_max_delay: float = 30.0

    @model_validator(mode="after")
    def sync_network_tools(self) -> "LLMConfig":
        if self.network_tools_enabled is not None:
            self.agent_network_tools_enabled = bool(self.network_tools_enabled)
        return self

    @field_validator("provider")
    @classmethod
    def validate_provider(cls, v: str) -> str:
        allowed = ("ollama", "openai", "openrouter", "anthropic")
        if v not in allowed:
            raise ValueError(f"LLM provider must be one of {allowed}, got '{v}'")
        return v

    @field_validator("agent_approval_mode")
    @classmethod
    def validate_approval_mode(cls, v: str) -> str:
        allowed = ("auto", "strict", "yolo")
        if v not in allowed:
            raise ValueError(f"agent_approval_mode must be one of {allowed}, got '{v}'")
        return v


class TelegramConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    enabled: bool = False
    bot_token: Optional[str] = None  # или TELEGRAM_BOT_TOKEN в окружении
    allowed_chat_ids: list = []  # fail-closed: пусто = никто не допущен
    config_path: str = "config.yaml"  # путь конфига для бота


class CommandsConfig(BaseModel):
    model_config = ConfigDict(
        extra="forbid"
    )  # опечатка в ключе должна падать валидацией, а не молча игнорироваться
    dictionary_path: str = "data/commands.json"
    apps_dictionary_path: str = "data/apps.json"
    fuzzy_threshold: float = 0.8
    execution_timeout: int = 30
    scenarios_path: Optional[str] = None
    # NLU (jarvis.modules.nlu) — см. CommandManager._maybe_init_nlu
    nlu_enabled: bool = True
    nlu_confidence_threshold: float = 0.65


class LoggingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    level: str = "INFO"
    file: str = "logs/jarvis.log"
    max_size: int = 10485760
    backup_count: int = 5

    @field_validator("level")
    @classmethod
    def validate_level(cls, v: str) -> str:
        allowed = ("DEBUG", "INFO", "WARNING", "ERROR")
        if v not in allowed:
            raise ValueError(f"Log level must be one of {allowed}, got '{v}'")
        return v


class WebSearchConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    provider: str = "duckduckgo"  # duckduckgo | brave | tavily
    brave_api_key: Optional[str] = None
    tavily_api_key: Optional[str] = None
    max_results: int = 5

    @field_validator("provider")
    @classmethod
    def validate_provider(cls, v: str) -> str:
        allowed = ("duckduckgo", "brave", "tavily")
        if v not in allowed:
            raise ValueError(f"Web search provider must be one of {allowed}, got '{v}'")
        return v


class MiscConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации
    temp_dir: str = "/tmp/jarvis"


class MCPServerConfig(BaseModel):
    """Один MCP-сервер (stdio-транспорт)."""

    model_config = ConfigDict(extra="forbid")
    name: str
    command: str
    args: list = []
    env: dict = {}


class MCPConfig(BaseModel):
    """Подключения к MCP-серверам (Model Context Protocol)."""

    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    servers: list[MCPServerConfig] = []


class JarvisConfig(BaseModel):
    """Полная схема конфигурации JARVIS"""

    model_config = ConfigDict(extra="forbid")  # опечатка в ключе = ошибка валидации

    audio: AudioConfig = Field(default_factory=AudioConfig)
    stt: STTConfig = Field(default_factory=STTConfig)
    vad: VADConfig = Field(default_factory=VADConfig)
    tts: TTSConfig = Field(default_factory=TTSConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    commands: CommandsConfig = Field(default_factory=CommandsConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    web_search: WebSearchConfig = Field(default_factory=WebSearchConfig)
    misc: MiscConfig = Field(default_factory=MiscConfig)
    telegram: TelegramConfig = Field(default_factory=TelegramConfig)
    mcp: MCPConfig = Field(default_factory=MCPConfig)


def strip_obsolete_sections(config: dict) -> List[str]:
    """
    Удаляет устаревшие секции (Vosk, Piper) из словаря конфига на месте.

    Returns:
        Список удалённых путей вида ``stt.vosk``.
    """
    removed: List[str] = []
    for section, keys in OBSOLETE_SECTIONS.items():
        sub = config.get(section)
        if not isinstance(sub, dict):
            continue
        for key in keys:
            if key in sub:
                sub.pop(key)
                removed.append(f"{section}.{key}")
    return removed


def validate_config(config: dict) -> dict:
    """
    Валидирует словарь конфига через pydantic-модель.
    Возвращает dict с заполненными значениями (defaults для пропущенных полей).

    Raises:
        ValueError: если конфиг не проходит валидацию
    """
    removed = strip_obsolete_sections(config)
    if removed:
        logger.warning(
            "⚠️ Игнорирую устаревшие секции конфига: %s (Vosk/Piper удалены)",
            ", ".join(removed),
        )
    validated = JarvisConfig(**config)
    return validated.model_dump()

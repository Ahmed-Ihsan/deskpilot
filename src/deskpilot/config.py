"""Configuration loading and the restore-token store.

Config lives in ``$XDG_CONFIG_HOME/deskpilot/config.toml``. Runtime state
(restore token, audit log) lives under ``$XDG_STATE_HOME/deskpilot``.
"""

from __future__ import annotations

import logging
import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
ALLOWED_SCHEMES = frozenset({"http", "https"})


class ConfigError(ValueError):
    """Raised when the configuration file is invalid or unsafe."""


@dataclass
class ModelConfig:
    name: str = "qwen3.5:9b"
    host: str = "http://127.0.0.1:11434"
    #: Room for a chat that covers several screens; 16k costs qwen3.5:9b ~200 MB over 8k.
    num_ctx: int = 16384
    keep_alive: str = "15m"
    temperature_agent: float = 0.1
    temperature_chat: float = 0.2
    timeout_s: float = 60.0


@dataclass
class CaptureConfig:
    max_side: int = 1280
    settle_ms: int = 500


@dataclass
class AgentConfig:
    max_steps: int = 25
    max_seconds: int = 300
    max_failures: int = 3
    history_steps: int = 6
    approve_every_step: bool = True
    type_confirm_chars: int = 200
    verify_retries: int = 2


@dataclass
class HotkeyConfig:
    # GNOME already uses Super+Space (input source) and Super+Escape (restore shortcuts).
    toggle: str = "<Super><Alt>space"
    stop: str = "<Super><Alt>Escape"


@dataclass
class UIConfig:
    force_xcb: bool = True
    #: how solid the window is, from 0.6 (most transparent) to 1.0
    opacity: float = 0.88
    #: "en", "ar", or "auto": Arabic with an Arabic locale or keyboard layout
    language: str = "auto"
    #: the owl chick on top of the window
    companion: bool = True


@dataclass
class VoiceConfig:
    """Spoken questions are heard and answered by one model, which must accept audio.

    One model for both, because an 8 GB GPU does not hold it next to the chat model and swapping
    takes ~5 s each way. Loading starts when the microphone opens.
    """

    model: str = "gemma4:e4b"


@dataclass
class DocumentsConfig:
    #: finds passages by meaning; without it the search is by words
    embed_model: str = "bge-m3"


@dataclass
class AgentsConfig:
    """Outside agents offered in the popup, by model. They use their own login and billing."""

    claude_models: list[str] = field(default_factory=lambda: ["haiku", "sonnet", "opus", "fable"])
    #: Most OpenCode models are billed per token, so only the flat-rate one is listed. Add others by
    #: the names that `opencode models` prints.
    opencode_models: list[str] = field(default_factory=lambda: ["zai-coding-plan/glm-5.3-flash"])
    timeout_s: float = 300.0


@dataclass
class ComputerConfig:
    """Warnings about this computer, given without being asked."""

    alerts: bool = True


@dataclass
class MemoryConfig:
    """Notes about earlier chats, per window (questions and answers only, never the screen)."""

    enabled: bool = True
    #: also keep the notes on disk, so they survive a restart (plain text, readable by you only)
    persist: bool = False
    days: int = 30


@dataclass
class PhoneConfig:
    """Linked phones ask over the local network. The switch for it is in the window, not here."""

    port: int = 47800


@dataclass
class WebConfig:
    """Web search through SearXNG on this computer. It is set up in the window, not here."""

    port: int = 47801


@dataclass
class Config:
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    documents: DocumentsConfig = field(default_factory=DocumentsConfig)
    computer: ComputerConfig = field(default_factory=ComputerConfig)
    agents: AgentsConfig = field(default_factory=AgentsConfig)
    phone: PhoneConfig = field(default_factory=PhoneConfig)
    web: WebConfig = field(default_factory=WebConfig)
    model: ModelConfig = field(default_factory=ModelConfig)
    capture: CaptureConfig = field(default_factory=CaptureConfig)
    agent: AgentConfig = field(default_factory=AgentConfig)
    hotkeys: HotkeyConfig = field(default_factory=HotkeyConfig)
    ui: UIConfig = field(default_factory=UIConfig)


SECTION_TYPES: dict[str, type[Any]] = {
    "computer": ComputerConfig,
    "agents": AgentsConfig,
    "voice": VoiceConfig,
    "documents": DocumentsConfig,
    "memory": MemoryConfig,
    "phone": PhoneConfig,
    "web": WebConfig,
    "model": ModelConfig,
    "capture": CaptureConfig,
    "agent": AgentConfig,
    "hotkeys": HotkeyConfig,
    "ui": UIConfig,
}


def _xdg_dir(env_var: str, fallback: str) -> Path:
    base = os.environ.get(env_var) or ""
    return Path(base) if base else Path.home() / fallback


def config_path() -> Path:
    """Return the path of the user's ``config.toml``."""
    return _xdg_dir("XDG_CONFIG_HOME", ".config") / "deskpilot" / "config.toml"


def state_dir() -> Path:
    """Return the directory for runtime state files."""
    return _xdg_dir("XDG_STATE_HOME", ".local/state") / "deskpilot"


def _read_toml(path: Path) -> dict[str, Any]:
    """Parse the TOML file at ``path``; a missing file yields an empty mapping."""
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError:
        return {}
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"invalid TOML in {path}: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"cannot read config {path}: {exc}") from exc


def _coerce(section: str, key: str, value: Any, default: Any) -> Any:
    """Check ``value`` against the type of the dataclass default and return it."""
    expected = type(default)
    name = f"[{section}].{key}"
    if expected is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"{name}: expected a number, got {type(value).__name__}")
        return float(value)
    if expected is int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"{name}: expected an integer, got {type(value).__name__}")
        return value
    if not isinstance(value, expected):
        raise ConfigError(
            f"{name}: expected {expected.__name__}, got {type(value).__name__}"
        )
    if expected is list and not all(isinstance(item, str) for item in value):
        raise ConfigError(f"{name}: expected a list of strings")
    return value


def _build_section(section: str, cls: type[Any], table: Any) -> Any:
    """Build one section dataclass from its TOML table, ignoring unknown keys."""
    if not isinstance(table, dict):
        raise ConfigError(f"[{section}] must be a table")
    defaults = cls()
    known = {f.name for f in fields(cls)}
    kwargs: dict[str, Any] = {}
    for key, value in table.items():
        if key not in known:
            logger.warning("ignoring unknown config key [%s].%s", section, key)
            continue
        kwargs[key] = _coerce(section, key, value, getattr(defaults, key))
    return cls(**kwargs)


def _check_loopback_host(host: str) -> None:
    """Reject any model host that is not a loopback http(s) URL (HLD S6)."""
    try:
        parts = urlsplit(host)
        hostname = parts.hostname
    except ValueError as exc:
        raise ConfigError(f"[model].host is not a valid URL: {host!r}") from exc
    if parts.scheme not in ALLOWED_SCHEMES or hostname not in LOOPBACK_HOSTS:
        raise ConfigError(
            f"[model].host must be a loopback http(s) URL "
            f"(127.0.0.1, localhost or ::1), got {host!r}"
        )


def load_config(path: Path | None = None) -> Config:
    """Load the configuration, falling back to defaults for missing values."""
    raw = _read_toml(config_path() if path is None else path)
    for key in raw:
        if key not in SECTION_TYPES:
            logger.warning("ignoring unknown config table [%s]", key)
    sections = {
        name: _build_section(name, cls, raw.get(name, {}))
        for name, cls in SECTION_TYPES.items()
    }
    config = Config(**sections)
    _check_loopback_host(config.model.host)
    for section, port in (("phone", config.phone.port), ("web", config.web.port)):
        if not 1024 <= port <= 65535:
            raise ConfigError(f"[{section}].port must be from 1024 to 65535, got {port}")
    return config


class RestoreTokenStore:
    """Persists the portal restore token with owner-only permissions."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = state_dir() / "restore_token" if path is None else path

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> str | None:
        """Return the stored token, or None if it is missing or empty."""
        try:
            token = self._path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return None
        return token or None

    def save(self, token: str) -> None:
        """Write ``token`` to disk, readable only by the owner."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(token)

    def clear(self) -> None:
        """Delete the stored token if present."""
        self._path.unlink(missing_ok=True)

"""Which models suit this computer, and whether they fit on its disk."""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

GB = 1_000_000_000

#: Download sizes in GB, as listed at ollama.com/library in December 2026. Only for the estimate that the
#: user sees before the download; during it the real numbers are shown.
SIZES = {
    "qwen3.5:9b": 6.6, "qwen3.5:2b": 2.7, "gemma4:e4b": 6.6, "gemma4:e2b": 4.6, "bge-m3": 1.2,
    "translategemma:4b": 3.3, "qwen2.5-coder:7b": 4.7,
}
#: Room that has to stay free after the download.
_SPARE_GB = 5.0


@dataclass(frozen=True)
class Machine:
    memory_gb: float  # as it is sold: 1024 * 1024 * 1024 bytes
    free_gb: float


@dataclass(frozen=True)
class Plan:
    """The models to install, best first. ``level`` names it for the user."""

    level: str  # "small", "medium" or "large"
    model: str
    voice_model: str
    embed_model: str = "bge-m3"
    special: tuple[str, ...] = ()

    @property
    def models(self) -> list[str]:
        return list(dict.fromkeys([self.model, self.voice_model, self.embed_model, *self.special]))


def look_at_machine(models_folder: Path | None = None) -> Machine:
    folder = models_folder or Path.home()
    return Machine(_memory_bytes() / 2**30, shutil.disk_usage(folder).free / GB)


def _memory_bytes() -> int:
    try:
        import psutil

        return psutil.virtual_memory().total
    except ImportError:  # Linux, where psutil is optional
        with open("/proc/meminfo", encoding="ascii") as lines:
            return next(int(line.split()[1]) * 1024 for line in lines if line.startswith("MemTotal"))


def make_plan(machine: Machine, special: str = "", installed: Sequence[str] = ()) -> Plan:
    """One model for everything on small computers: two do not fit in memory together."""
    if machine.memory_gb < 7:  # part of it can be reserved, so "8 GB" may be reported as 7.6
        return Plan("small", "qwen3.5:2b", "qwen3.5:2b")
    if machine.memory_gb < 14.5:
        return Plan("small", "gemma4:e2b", "gemma4:e2b")
    extra = (special,) if special else ()
    both = all(is_installed(name, installed) for name in ("qwen3.5:9b", "gemma4:e4b"))
    if machine.memory_gb < 23 and not both:  # who already has both keeps them
        return Plan("medium", "gemma4:e4b", "gemma4:e4b", special=extra)
    return Plan("large", "qwen3.5:9b", "gemma4:e4b", special=extra)


def download_gb(models: Sequence[str], installed: Sequence[str] = ()) -> float:
    return sum(SIZES.get(name, 0.0) for name in models if not is_installed(name, installed))


def is_installed(name: str, installed: Sequence[str]) -> bool:
    return name in installed or (":" not in name and f"{name}:latest" in installed)


def enough_space(machine: Machine, models: Sequence[str], installed: Sequence[str] = ()) -> bool:
    return machine.free_gb >= download_gb(models, installed) + _SPARE_GB


def hears_speech(model: str) -> bool:
    return model.startswith("gemma4:e")

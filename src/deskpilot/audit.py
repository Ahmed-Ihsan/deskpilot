"""Append-only JSON Lines audit log. Images and audio are never written (HLD 4.11)."""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from deskpilot.config import state_dir

logger = logging.getLogger(__name__)

DROPPED_KEYS = frozenset({"image", "images", "audio", "wav", "png"})
BYTES_PLACEHOLDER = "<bytes omitted>"
_FILE_MODE = 0o600


def _sanitize(value: Any) -> Any:
    """Recursively drop media keys and replace raw bytes with a placeholder."""
    if isinstance(value, dict):
        return {
            str(key): _sanitize(item)
            for key, item in value.items()
            if str(key) not in DROPPED_KEYS
        }
    if isinstance(value, (list, tuple)):
        return [_sanitize(item) for item in value]
    if isinstance(value, (bytes, bytearray)):
        return BYTES_PLACEHOLDER
    return value


def _iso_utc(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, tz=UTC).isoformat(timespec="seconds")


class AuditLog:
    """Writes one JSON object per line; never raises on write failure."""

    def __init__(
        self,
        path: Path | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._path = state_dir() / "audit.jsonl" if path is None else path
        self._clock = clock

    @property
    def path(self) -> Path:
        return self._path

    def write(self, record: dict[str, Any]) -> None:
        """Append ``record`` as one line, prefixed with a UTC ``ts``."""
        try:
            line = self._encode(record)
            self._append(line)
        except Exception:  # noqa: BLE001 - audit must never break the caller
            logger.exception("failed to write audit record to %s", self._path)

    def _encode(self, record: dict[str, Any]) -> str:
        body = {
            key: value
            for key, value in _sanitize(record).items()
            if key != "ts"
        }
        entry = {"ts": _iso_utc(self._clock()), **body}
        return json.dumps(entry, ensure_ascii=False, default=str) + "\n"

    def _append(self, line: str) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, _FILE_MODE)
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            handle.write(line)

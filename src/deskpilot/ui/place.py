"""Remembers where the user left the popup."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QSize

log = logging.getLogger(__name__)


class WindowPlace:
    """A position in a small JSON file; None until the window was moved."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self.position = self._load()

    def save(self, position: QPoint | None) -> None:
        self.position = position
        if self._path is None:
            return
        try:
            if position is None:
                self._path.unlink(missing_ok=True)
                return
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps({"x": position.x(), "y": position.y()}), encoding="utf-8")
        except OSError as exc:
            log.warning("could not save the window position: %s", exc)

    def _load(self) -> QPoint | None:
        if self._path is None:
            return None
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return QPoint(int(data["x"]), int(data["y"]))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("ignoring the saved window position: %s", exc)
            return None


def keep_inside(position: QPoint, size: QSize, area: QRect) -> QPoint:
    """The nearest position that keeps the whole window inside ``area`` (its top-left if too big)."""
    x = max(area.left(), min(position.x(), area.left() + area.width() - size.width()))
    y = max(area.top(), min(position.y(), area.top() + area.height() - size.height()))
    return QPoint(x, y)

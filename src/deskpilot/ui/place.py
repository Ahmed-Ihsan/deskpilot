"""Remembers where the user left the popup and how large they made it and its text."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QSize, Qt

from deskpilot.ui.theme import MAX_TEXT, MIN_TEXT, USUAL_TEXT

log = logging.getLogger(__name__)


class WindowPlace:
    """A position and a size in a small JSON file; each is None until the user chose it.

    ``text`` is the size of the text in percent.
    """

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        data = self._load()
        position, size = _pair(data, "x", "y"), _pair(data, "width", "height")
        self.position = QPoint(*position) if position else None
        self.size = QSize(*size) if size else None
        self.text = _percent(data.get("text", USUAL_TEXT))

    def save(self, position: QPoint | None) -> None:
        self.position = position
        self._write()

    def save_size(self, size: QSize | None) -> None:
        self.size = size
        self._write()

    def save_text(self, percent: int) -> None:
        self.text = percent
        self._write()

    def _write(self) -> None:
        if self._path is None:
            return
        data = {}
        if self.position is not None:
            data.update(x=self.position.x(), y=self.position.y())
        if self.size is not None:
            data.update(width=self.size.width(), height=self.size.height())
        if self.text != USUAL_TEXT:
            data.update(text=self.text)
        try:
            if not data:
                self._path.unlink(missing_ok=True)
                return
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(data), encoding="utf-8")
        except OSError as exc:
            log.warning("could not save the window's place: %s", exc)

    def _load(self) -> dict:
        if self._path is None:
            return {}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            log.warning("ignoring the saved window place: %s", exc)
            return {}
        return data if isinstance(data, dict) else {}


def _percent(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        log.warning("ignoring the saved size of the text: %r", value)
        return USUAL_TEXT
    return max(MIN_TEXT, min(MAX_TEXT, value))


def _pair(data: dict, first: str, second: str) -> tuple[int, int] | None:
    """Two numbers that only make sense together."""
    if first not in data and second not in data:
        return None
    try:
        return int(data[first]), int(data[second])
    except (KeyError, ValueError, TypeError, OverflowError) as exc:
        log.warning("ignoring the saved %s and %s of the window: %r", first, second, exc)
        return None


def keep_inside(position: QPoint, size: QSize, area: QRect) -> QPoint:
    """The nearest position that keeps the whole window inside ``area`` (its top-left if too big)."""
    x = max(area.left(), min(position.x(), area.left() + area.width() - size.width()))
    y = max(area.top(), min(position.y(), area.top() + area.height() - size.height()))
    return QPoint(x, y)


def stretched(start: QRect, edges: Qt.Edge, by: QPoint, smallest: QSize, area: QRect) -> QRect:
    """``start`` with ``edges`` moved by ``by``; the other edges stay where they are.

    Not smaller than ``smallest`` and, as far as that allows, not beyond ``area``.
    """
    left, top = start.x(), start.y()
    right, bottom = left + start.width(), top + start.height()
    if edges & Qt.Edge.LeftEdge:
        left = min(max(left + by.x(), area.x()), right - smallest.width())
    if edges & Qt.Edge.RightEdge:
        right = max(min(right + by.x(), area.x() + area.width()), left + smallest.width())
    if edges & Qt.Edge.BottomEdge:
        bottom = max(min(bottom + by.y(), area.y() + area.height()), top + smallest.height())
    return QRect(left, top, right - left, bottom - top)

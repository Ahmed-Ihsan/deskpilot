"""Small buttons under an answer: what can be done next."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from deskpilot.ui.strings import Translate


class ChipRow(QWidget):
    #: the name of the chip
    pressed = Signal(str)

    def __init__(self, translate: Translate, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._t = translate
        self.chips: dict[str, QPushButton] = {}
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(4, 0, 4, 0)
        self._row.setSpacing(8)
        self._row.addStretch(1)
        self.hide()

    def offer(self, names: Sequence[str]) -> None:
        """Show these chips; none hides the row."""
        for button in self.chips.values():
            self._row.removeWidget(button)
            button.hide()
            button.deleteLater()
        self.chips = {}
        for i, name in enumerate(names):
            button = QPushButton(self._t(f"chip_{name}"))
            button.setProperty("choice", "true")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, chosen=name: self.pressed.emit(chosen))
            self.chips[name] = button
            self._row.insertWidget(i, button)
        self.setVisible(bool(names))

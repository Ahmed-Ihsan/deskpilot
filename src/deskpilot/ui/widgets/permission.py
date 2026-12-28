"""Asks for permission to look at the screen, and says what it is for."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from deskpilot.ui.strings import Translate


class PermissionBar(QFrame):
    allowed = Signal()

    def __init__(self, translate: Translate, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._t = translate
        self.setObjectName("preview")  # amber, like everything that waits for the user
        self.words = QLabel(translate("see_ask"))
        self.words.setWordWrap(True)
        self.button = QPushButton(translate("see_allow"))
        self.button.setObjectName("approve")
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.clicked.connect(self.allowed)
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 10, 12, 10)
        row.setSpacing(12)
        row.addWidget(self.words, 1)
        row.addWidget(self.button)
        self.hide()

    def show_waiting(self) -> None:
        """The system was asked; the rest happens in its settings."""
        self.words.setText(self._t("see_restart"))
        self.button.setText(self._t("see_open"))

"""What an empty chat shows: what can be asked, and the three things to ask about."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from deskpilot.ui.strings import Translate
from deskpilot.ui.theme import TEXT, icon


class StartView(QWidget):
    #: "screen", "documents" or "computer"
    chosen = Signal(str)

    def __init__(self, translate: Translate, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        title, _, tip = translate("empty").partition("\n")
        self.title = QLabel(title.rstrip("."))
        self.title.setObjectName("startTitle")
        self.tip = QLabel(tip)
        self.tip.setObjectName("screenNote")
        self.choices: dict[str, QPushButton] = {}
        row = QHBoxLayout()
        row.setSpacing(8)
        for name, picture in (("screen", "screen"), ("documents", "document"), ("computer", "gauge")):
            button = QPushButton(translate(f"start_{name}"))
            button.setProperty("choice", "true")
            button.setIcon(icon(picture, TEXT, 18))
            button.setIconSize(QSize(18, 18))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, chosen=name: self.chosen.emit(chosen))
            self.choices[name] = button
            row.addWidget(button)
        row.addStretch(1)
        column = QVBoxLayout(self)
        column.setContentsMargins(4, 8, 4, 0)
        column.setSpacing(4)
        column.addWidget(self.title)
        column.addWidget(self.tip)
        column.addSpacing(8)
        column.addLayout(row)
        column.addStretch(1)
        for label in (self.title, self.tip):
            label.setWordWrap(True)

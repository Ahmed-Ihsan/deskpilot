"""What an empty chat shows: what can be asked, and the actions of the specialty."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from deskpilot.core.specialties import GENERAL, Specialty
from deskpilot.ui.strings import Translate
from deskpilot.ui.theme import TEXT, icon


class StartView(QWidget):
    #: id of an action
    chosen = Signal(str)

    def __init__(self, translate: Translate, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._t = translate
        self.title, self.tip = QLabel(), QLabel()
        self.title.setObjectName("startTitle")
        self.tip.setObjectName("screenNote")
        self.choices: dict[str, QPushButton] = {}
        self._grid = QGridLayout()
        self._grid.setSpacing(8)
        row = QHBoxLayout()
        row.addLayout(self._grid)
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
        self.show_pack(GENERAL, "en")

    def show_pack(self, pack: Specialty, language: str) -> None:
        title, _, tip = self._t("empty").partition("\n")
        special = pack.id != GENERAL.id
        name = pack.name.of(language)
        self.title.setText(self._t("start_title", field=name[:1].lower() + name[1:]) if special else title.rstrip("."))
        self.tip.setText(self._t("start_tip") if special else tip)
        for button in self.choices.values():
            self._grid.removeWidget(button)
            button.hide()
            button.deleteLater()
        self.choices = {}
        columns = 3 if len(pack.actions) == 3 else 2
        for i, action in enumerate(pack.actions):
            words = self._t.speak(action.label.of(language))
            button = QPushButton(words)
            button.setProperty("choice", "true")
            button.setIcon(icon(action.icon, TEXT, 18))
            button.setIconSize(QSize(18, 18))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, chosen=action.id: self.chosen.emit(chosen))
            self.choices[action.id] = button
            self._grid.addWidget(button, i // columns, i % columns)

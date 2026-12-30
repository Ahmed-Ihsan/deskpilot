"""Link phones: one switch, a code to scan, and the phones that may ask.

The window only asks and shows. ``app.py`` switches, makes the codes and calls ``show_state``.
"""

from __future__ import annotations

import io
from collections.abc import Sequence

import segno
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QGuiApplication, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from deskpilot.core.grammar import Gender
from deskpilot.phone.registry import CODE_SECONDS, Phone
from deskpilot.ui.strings import Language, translator
from deskpilot.ui.theme import FONT_FAMILIES, icon, load_fonts, stylesheet
from deskpilot.ui.widgets import DragHeader, SkyCard

SIZE = QSize(680, 520)
_CODE_SIDE = 280
_QUIET = 4


def draw_code(link: str) -> QPixmap:
    """Dark on white with the quiet border that scanners need, whatever the colours of the window."""
    code = segno.make(link, error="m", micro=False)
    out = io.BytesIO()
    code.save(out, kind="png", scale=max(1, -(-_CODE_SIDE // code.symbol_size(border=_QUIET)[0])), border=_QUIET)
    picture = QPixmap()
    picture.loadFromData(out.getvalue(), "PNG")
    return picture


class PhoneWindow(QWidget):
    switched = Signal(bool)
    #: the code shown is about to end
    code_wanted = Signal()
    #: id of a phone
    removed = Signal(str)
    closed = Signal()

    def __init__(self, language: Language, address: Gender, companion: str, opacity: float = 0.97) -> None:
        super().__init__()
        self.words = translator(language, address, "m" if companion == "leo" else "f")
        self.link = ""
        self.remove_buttons: dict[str, QPushButton] = {}
        self._on = False
        self.renewal = QTimer(self)
        self.renewal.setInterval((CODE_SECONDS - 10) * 1000)
        self.renewal.timeout.connect(self.code_wanted)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(self.words("phone_title"))
        self.setFixedSize(SIZE)
        load_fonts()
        font = QFont(self.font())
        font.setFamilies(FONT_FAMILIES)
        self.setFont(font)
        self.setStyleSheet(stylesheet())
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft if language == "ar" else Qt.LayoutDirection.LeftToRight)
        self._build("lion" if companion == "leo" else "moon", opacity)
        if screen := QGuiApplication.primaryScreen():
            self.move(screen.availableGeometry().center() - self.rect().center())

    def show_state(self, enabled: bool, phones: Sequence[Phone], link: str, problem: str = "") -> None:
        """``link``: what the code says, "" if this computer is on no network. ``problem``: "port" or ""."""
        self._on, self.link = enabled, link
        self.switch.setText(self.words("phone_off" if enabled else "phone_on"))
        self.switch.setProperty("primary", "false" if enabled else "true")
        self.switch.setProperty("choice", "true" if enabled else "false")
        self.switch.style().unpolish(self.switch)
        self.switch.style().polish(self.switch)
        self.alarm.setText(self.words("phone_port") if problem else "")
        self.alarm.setVisible(bool(problem))
        self.code.setVisible(bool(link))
        self.copy_button.setVisible(bool(link))
        self.copy_button.setText(self.words("phone_copy"))
        self.note.setText(self.words("phone_scan" if link else "phone_no_network" if enabled else "phone_about"))
        if link:
            self.code.setPixmap(draw_code(link))
            self.code.setFixedSize(self.code.pixmap().size())
            self.renewal.start()
        else:
            self.renewal.stop()
        self._show_phones(phones)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        self.renewal.stop()
        self.closed.emit()
        super().closeEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------ building

    def _build(self, emblem: str, opacity: float) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = SkyCard(self, opacity, emblem)
        card.set_quiet(True)
        outer.addWidget(card)
        column = QVBoxLayout(card)
        column.setContentsMargins(34, 14, 34, 24)
        column.setSpacing(12)

        header = DragHeader()
        top = QHBoxLayout(header)
        top.setContentsMargins(0, 0, 0, 0)
        title = QLabel(self.words("phone_title"))
        title.setObjectName("pageTitle")
        close = QPushButton()
        close.setProperty("compact", "true")
        close.setIcon(icon("close"))
        close.setToolTip(self.words("phone_close"))
        close.setAccessibleName(self.words("phone_close"))
        close.clicked.connect(self.close)
        top.addWidget(title)
        top.addStretch(1)
        top.addWidget(close)
        column.addWidget(header)

        row = QHBoxLayout()
        row.setSpacing(26)
        self.code = QLabel()
        self.code.setAccessibleName(self.words("phone_code"))
        self.code.hide()
        row.addWidget(self.code, 0, Qt.AlignmentFlag.AlignTop)
        side = QVBoxLayout()
        side.setSpacing(10)
        self.note = self._label("body")
        self.alarm = self._label("alarm")
        self.alarm.hide()
        self.switch = QPushButton()
        self.switch.clicked.connect(lambda: self.switched.emit(not self._on))
        self.copy_button = QPushButton()
        self.copy_button.setIcon(icon("copy"))
        self.copy_button.setProperty("quiet", "true")
        self.copy_button.clicked.connect(self._copy)
        side.addWidget(self.note)
        side.addWidget(self.alarm)
        buttons = QHBoxLayout()
        buttons.addWidget(self.switch)
        buttons.addWidget(self.copy_button)
        buttons.addStretch(1)
        side.addLayout(buttons)
        self._list_title = self._label("tileTitle")
        self._list_title.setText(self.words("phone_linked"))
        side.addWidget(self._list_title)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea, QWidget#phones { background: transparent; border: none; }")
        inside = QWidget()
        inside.setObjectName("phones")
        self._list = QVBoxLayout(inside)
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.addStretch(1)
        scroll.setWidget(inside)
        side.addWidget(scroll, 1)
        row.addLayout(side, 1)
        column.addLayout(row, 1)

    @staticmethod
    def _label(name: str) -> QLabel:
        label = QLabel()
        label.setObjectName(name)
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)  # names come from phones
        return label

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.link)
        self.copy_button.setText(self.words("phone_copied"))

    def _show_phones(self, phones: Sequence[Phone]) -> None:
        while self._list.count() > 1:
            row = self._list.takeAt(0).widget()
            row.hide()
            row.deleteLater()
        self.remove_buttons = {}
        self._list_title.setVisible(bool(phones))
        for phone in phones:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            words = self._label("screenTitle")
            side = "\u200f" if self.layoutDirection() is Qt.LayoutDirection.RightToLeft else "\u200e"
            words.setText(f"{side}{phone.name}\n{side}\u2066{phone.since}\u2069")
            remove = QPushButton(self.words("phone_remove"))
            remove.setProperty("quiet", "true")
            remove.setAccessibleName(self.words("documents_remove", name=phone.name))
            remove.clicked.connect(lambda _=False, chosen=phone.id: self._remove(chosen))
            self.remove_buttons[phone.id] = remove
            line.addWidget(words, 1)
            line.addWidget(remove)
            self._list.insertWidget(self._list.count() - 1, row)

    def _remove(self, phone_id: str) -> None:
        """The first press asks, the second removes."""
        button = self.remove_buttons[phone_id]
        sure = self.words("phone_remove_sure")
        if button.text() == sure:
            self.removed.emit(phone_id)
        else:
            button.setText(sure)
            button.setAccessibleName(sure)

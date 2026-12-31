"""Web search: first a card that says what leaves the computer, then the sources to choose from."""

from __future__ import annotations

import html
from collections.abc import Sequence

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from deskpilot.core.web_search import Source
from deskpilot.ui.strings import Translate
from deskpilot.ui.theme import px

_ROW = 46
_ROWS_SHOWN = 4


class SourcesPanel(QWidget):
    #: the request that waits for the setup
    setup_wanted = Signal(str)
    #: numbers of the ticked sources
    chosen = Signal(tuple)

    def __init__(self, translate: Translate) -> None:
        super().__init__()
        self._t = translate
        self._request = ""
        self._boxes: list[QCheckBox] = []
        self._busy = False
        self.setObjectName("panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.title = QLabel()
        self.title.setObjectName("verdict")
        self.words = QLabel(translate("web_setup"))
        self.words.setWordWrap(True)

        self._rows = QVBoxLayout()
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(0)
        holder = QWidget()
        holder.setLayout(self._rows)
        self._scroll = QScrollArea()
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self._scroll.setWidget(holder)

        self.go_button, self.cancel_button = QPushButton(), QPushButton(translate("web_cancel"))
        self.go_button.setProperty("choice", "true")
        self.cancel_button.setProperty("chip", "true")
        for button in (self.go_button, self.cancel_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.go_button.clicked.connect(self._go)
        self.cancel_button.clicked.connect(self.put_away)
        buttons = QHBoxLayout()
        buttons.addWidget(self.go_button)
        buttons.addWidget(self.cancel_button)
        buttons.addStretch(1)

        column = QVBoxLayout(self)
        column.setContentsMargins(14, 10, 10, 10)
        column.setSpacing(8)
        for widget in (self.title, self.words, self._scroll):
            column.addWidget(widget)
        column.addLayout(buttons)
        self.hide()

    def show_setup(self, request: str) -> None:
        self._request = request
        self._fill(())
        self.title.setText(self._t("web_setup_title"))
        self.go_button.setText(self._t("web_setup_go"))
        self.words.show()
        self._scroll.hide()
        self._refresh()
        self.show()

    def show_sources(self, sources: Sequence[Source]) -> None:
        self._fill(sources)
        self.title.setText(self._t("web_choose"))
        self.go_button.setText(self._t("web_add"))
        self.words.hide()
        self._scroll.show()
        self.fit_text()
        self._refresh()
        self.show()

    def put_away(self) -> None:
        self._fill(())
        self.hide()

    def set_busy(self, busy: bool) -> None:
        """Nothing can be added while a question is being answered."""
        self._busy = busy
        self._refresh()

    def fit_text(self) -> None:
        """Another text size was chosen."""
        for place in range(self._rows.count()):
            self._rows.itemAt(place).widget().setFixedHeight(px(_ROW))
        self._scroll.setFixedHeight(px(_ROW) * min(_ROWS_SHOWN, len(self._boxes)))

    def _refresh(self) -> None:
        choosing = not self._scroll.isHidden()
        self.go_button.setEnabled(not self._busy and (not choosing or any(box.isChecked() for box in self._boxes)))

    def _go(self) -> None:
        ticked = tuple(number for number, box in enumerate(self._boxes) if box.isChecked())
        choosing = not self._scroll.isHidden()
        self.put_away()
        if choosing:
            self.chosen.emit(ticked)
        else:
            self.setup_wanted.emit(self._request)

    def _fill(self, sources: Sequence[Source]) -> None:
        while item := self._rows.takeAt(0):
            row = item.widget()  # the item forgets it as soon as it has no parent
            row.setParent(None)
            row.deleteLater()
        self._boxes = []
        for source in sources:
            self._rows.addWidget(self._row(source))

    def _row(self, source: Source) -> QWidget:
        box = QCheckBox()
        box.setChecked(source.ticked)
        box.setAccessibleName(source.title)
        box.toggled.connect(self._refresh)
        self._boxes.append(box)
        title = _OneLine(source.title, box)
        kind = self._t("web_pdf") if source.pdf else self._t("web_page")
        note = _OneLine(f"{kind} · \u2068{source.site}\u2069 · \u2068{source.extract}\u2069", box)
        note.setObjectName("screenNote")
        # A tooltip would take the text of a web page for HTML.
        tip = f"<p>{html.escape(source.title)}</p><p>{html.escape(source.url)}</p><p>{html.escape(source.extract)}</p>"
        title.setToolTip(tip)
        note.setToolTip(tip)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(title)
        texts.addWidget(note)
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 2, 4, 2)
        line.setSpacing(8)
        line.addWidget(box)
        line.addLayout(texts, 1)
        return row


class _OneLine(QLabel):
    """Untrusted text, cut to the width there is. A click on it ticks the box."""

    def __init__(self, text: str, box: QCheckBox) -> None:
        super().__init__(text)
        self._whole, self._box = text, box
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(0, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self.setText(QFontMetrics(self.font()).elidedText(self._whole, Qt.TextElideMode.ElideRight, self.width()))

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self._box.toggle()

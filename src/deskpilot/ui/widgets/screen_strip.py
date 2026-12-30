"""Shows which screens an answer is about, as small pictures of them."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from deskpilot.events import ScreenRef
from deskpilot.ui.strings import Translate
from deskpilot.ui.theme import accent, px

_CURRENT = QSize(76, 48)
_EARLIER = QSize(50, 32)
_TITLE_WIDTH = 250


class _Thumbnail(QLabel):
    def __init__(self, size: QSize, edge: str) -> None:
        super().__init__()
        self._edge = QColor(edge)
        self.setFixedSize(size)

    def show_png(self, png: bytes) -> None:
        source = QPixmap()
        source.loadFromData(png)
        canvas = QPixmap(self.size() * 2)
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(canvas.rect()).adjusted(2, 2, -2, -2), 10, 10)
        painter.setClipPath(shape)
        painter.fillPath(shape, QColor(255, 255, 255, 26))
        if not source.isNull():
            painter.drawPixmap(canvas.rect(), source.scaled(
                canvas.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation))
        painter.setClipping(False)
        painter.setPen(QPen(self._edge, 3))
        painter.drawPath(shape)
        painter.end()
        canvas.setDevicePixelRatio(2)
        self.setPixmap(canvas)


class ScreenStrip(QWidget):
    """The current screen with its name, then the earlier ones the chat can still use."""

    def __init__(self, translate: Translate, slots: int = 2) -> None:
        super().__init__()
        self._t = translate
        self._name_shown = ""
        self._current = _Thumbnail(_CURRENT, accent())
        self.title = QLabel()
        self.title.setObjectName("screenTitle")
        self.note = QLabel()
        self.note.setObjectName("screenNote")
        for label in (self.title, self.note):
            label.setTextFormat(Qt.TextFormat.PlainText)  # window titles are untrusted
        self._earlier = [_Thumbnail(_EARLIER, "#7a78b0") for _ in range(slots)]

        words = QVBoxLayout()
        words.setSpacing(2)
        words.addStretch(1)
        words.addWidget(self.title)
        words.addWidget(self.note)
        words.addStretch(1)
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 7, 10, 7)
        row.setSpacing(10)
        self.setObjectName("panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        row.addWidget(self._current)
        row.addLayout(words, 1)
        for thumbnail in self._earlier:
            row.addWidget(thumbnail)
        self.hide()

    def show_screens(self, current: ScreenRef, earlier: Sequence[ScreenRef], notes: int) -> None:
        self._current.show_png(current.png)
        # Next to the picture, whatever language the title is in.
        side = (Qt.AlignmentFlag.AlignRight if self.layoutDirection() is Qt.LayoutDirection.RightToLeft
                else Qt.AlignmentFlag.AlignLeft)
        for label in (self.title, self.note):
            label.setAlignment(side | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self._name_shown = self._name(current)
        self.fit_text()
        self.title.setToolTip("")
        self.note.setText(self._t("notes", n=notes) if notes else "")
        self.note.setVisible(bool(notes))
        latest_first = list(reversed(earlier))
        for i, thumbnail in enumerate(self._earlier):
            thumbnail.setVisible(i < len(latest_first))
            if i < len(latest_first):
                thumbnail.show_png(latest_first[i].png)
                # Tooltips would render markup, so angle brackets are removed from the title.
                name = self._name(latest_first[i]).replace("<", "").replace(">", "")
                thumbnail.setToolTip(self._t("earlier", name=name))
        self.show()

    def fit_text(self) -> None:
        """Also when another text size was chosen."""
        self.title.ensurePolished()
        self.title.setText(self._elided(self._name_shown))

    def _name(self, screen: ScreenRef) -> str:
        return screen.title or self._t("screen", n=screen.number)

    def _elided(self, text: str) -> str:
        return self.title.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, px(_TITLE_WIDTH))

"""The parts of the window itself: the header that moves it, the edges that resize it, the activity line."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QLinearGradient, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QStyle, QWidget


class DragHeader(QWidget):
    """Dragging it moves the window. Buttons inside keep working."""

    moved = Signal()
    reset = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._grab: QPoint | None = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if QGuiApplication.platformName() == "wayland":
            # Only the compositor can move a Wayland window, and it reports no position back.
            self.window().windowHandle().startSystemMove()
            return
        self._grab = event.globalPosition().toPoint() - self.window().pos()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if self._grab is not None:
            self.window().move(event.globalPosition().toPoint() - self._grab)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if self._grab is not None:
            self._grab = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.moved.emit()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        self._grab = None
        self.reset.emit()


class ResizeHandle(QWidget):
    """Lies over an edge or a corner of the window; dragging it asks for another size."""

    started = Signal()
    #: how far the pointer went since ``started``
    pulled = Signal(QPoint)
    finished = Signal()

    def __init__(self, edges: Qt.Edge, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.edges = edges
        self._grab: QPoint | None = None
        self._marked = False
        if edges == Qt.Edge.BottomEdge:
            shape = Qt.CursorShape.SizeVerCursor
        elif not edges & Qt.Edge.BottomEdge:
            shape = Qt.CursorShape.SizeHorCursor
        elif edges & Qt.Edge.LeftEdge:
            shape = Qt.CursorShape.SizeBDiagCursor
        else:
            shape = Qt.CursorShape.SizeFDiagCursor
        self.setCursor(shape)

    def set_marked(self, marked: bool) -> None:
        """Show faint lines, so that people see that the window can be resized."""
        self._marked = marked
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._grab = event.globalPosition().toPoint()
        self.started.emit()
        if QGuiApplication.platformName() == "wayland":
            # The compositor resizes and keeps the release to itself; the window ends it.
            self._grab = None
            self.window().windowHandle().startSystemResize(self.edges)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if self._grab is not None:
            self.pulled.emit(event.globalPosition().toPoint() - self._grab)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self._let_go()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._let_go()  # a hidden window gets no release
        super().hideEvent(event)

    def _let_go(self) -> None:
        if self._grab is not None:
            self._grab = None
            self.finished.emit()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        if not self._marked:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(255, 255, 255, 110), 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        if self.edges & Qt.Edge.LeftEdge:
            painter.translate(self.width(), 0)
            painter.scale(-1, 1)
        # Inside the round corner of the card.
        end = self.width() - 6.5
        for length in (4.0, 8.0):
            painter.drawLine(QPointF(end - length, end), QPointF(end, end - length))


class ActivityLine(QWidget):
    """A hairline under the header; a light runs along it while something is going on."""

    _STEP_MS = 33

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(2)
        self._color: QColor | None = None
        self._at = 0.0
        self._share: float | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(self._STEP_MS)
        self._timer.timeout.connect(self._advance)

    def show_activity(self, color: str | None) -> None:
        """``color`` of the running light, or None when idle."""
        self._color = QColor(color) if color else None
        animated = self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration) > 0
        if self._color is not None and animated:
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def show_share(self, share: float | None) -> None:
        """How much of a long piece of work is done, from 0 to 1; None if that is not known."""
        self._share = share
        self.update()

    def _advance(self) -> None:
        self._at = (self._at + self._STEP_MS / 1400) % 1.0
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.fillRect(0, 0, self.width(), 1, QColor(255, 255, 255, 34))
        if self._color is None:
            return
        if self._share is not None:
            done = round(self.width() * max(0.02, min(1.0, self._share)))
            rtl = self.layoutDirection() is Qt.LayoutDirection.RightToLeft
            painter.fillRect(self.width() - done if rtl else 0, 0, done, 2, self._color)
            return
        if not self._timer.isActive():  # animations are off: a steady line says the same
            painter.fillRect(self.rect(), self._color)
            return
        width = self.width() * 0.35
        left = self._at * (self.width() + width) - width
        light = QLinearGradient(left, 0, left + width, 0)
        clear = QColor(self._color)
        clear.setAlpha(0)
        for stop, color in ((0.0, clear), (0.5, self._color), (1.0, clear)):
            light.setColorAt(stop, color)
        painter.fillRect(self.rect(), light)

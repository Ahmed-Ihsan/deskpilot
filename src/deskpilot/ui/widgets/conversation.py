"""Read-only conversation view.

All text is inserted with ``QTextCursor.insertText`` (never ``insertHtml``), so model and
user text is never interpreted as markup. Each message is its own block whose layout
direction follows its first strong character, so Arabic and English lines both read
correctly.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QTextBrowser, QWidget

from deskpilot.ui.theme import AMBER, CYAN, GREEN, MUTED, RED, TEXT, accent

from .bidi import text_direction
from .richtext import CODE, PLAIN, insert_markdown
from .start_view import StartView

USER_COLOR = CYAN
ASSISTANT_COLOR = TEXT
OK_COLOR = GREEN
WARN_COLOR = AMBER
ERROR_COLOR = RED
MUTED_COLOR = MUTED
_LINE_HEIGHT = 112  # percent; Arabic marks need the room
#: ``userState`` of a block that holds a question; ``richtext`` marks code the same way.
_QUESTION = 2
_CODE_PANEL = QColor(13, 14, 40, 215)


class ConversationView(QTextBrowser):
    #: True with the first message, False when the chat is cleared
    filled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setOpenLinks(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # everything wraps
        self.horizontalScrollBar().rangeChanged.connect(self._stay_in_place)
        self.document().setDocumentMargin(8)  # room for the bubble of the first question
        self.setOpenExternalLinks(False)
        self._has_content = False
        self._assistant_open = False
        self._answer = ""
        self._answer_start = 0
        self._question_start = 0
        self._start: StartView | None = None
        self._bubble = QColor(accent())
        self._bubble.setAlpha(46)

    def set_start(self, start: StartView) -> None:
        """What to show while nothing was said yet."""
        self._start = start
        start.setParent(self)
        start.setGeometry(self.viewport().geometry())
        start.show()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if self._start is not None:
            self._start.setGeometry(self.viewport().geometry())

    def content_height(self) -> int:
        """Height that shows the whole conversation without scrolling."""
        return round(self.document().size().height()) if self._has_content else 0

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        """The height the window gives it, instead of Qt's fixed 192 pixels."""
        return QSize(super().sizeHint().width(), self.minimumHeight())

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        """Panels behind questions and code; the document's own backgrounds have no round corners."""
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.translate(0, -self.verticalScrollBar().value())
        for area, color in self._panels():
            painter.setBrush(color)
            painter.drawRoundedRect(area, 11, 11)
        painter.end()
        super().paintEvent(event)

    def _panels(self) -> list[tuple[QRectF, QColor]]:
        found: list[tuple[QRectF, QColor]] = []
        block, before = self.document().begin(), PLAIN
        while block.isValid():
            state = block.userState()
            if state in (_QUESTION, CODE):
                lines = block.layout().boundingRect().translated(block.layout().position())
                if state == CODE:
                    area = QRectF(2, lines.top() - 6, self.viewport().width() - 4, lines.height() + 12)
                    if before == CODE:  # one panel for all lines
                        area = found.pop()[0].united(area)
                    found.append((area, _CODE_PANEL))
                else:
                    shown = [block.layout().lineAt(i).naturalTextRect() for i in range(block.layout().lineCount())]
                    text = shown[0]
                    for line in shown[1:]:
                        text = text.united(line)
                    text.translate(block.layout().position())
                    found.append((text.adjusted(-12, -6, 12, 7), self._bubble))
            before, block = state, block.next()
        return found

    # ------------------------------------------------------------ messages

    def add_line(self, text: str, color: str = ASSISTANT_COLOR) -> None:
        """Append a complete message as a new paragraph."""
        self._assistant_open = False
        cursor = self._begin_block(text)
        self._question_start = cursor.position()
        cursor.insertText(text, self._char_format(color))
        if color == USER_COLOR:
            self._mark_question(cursor)
        self._scroll_to_end()

    def append_assistant(self, chunk: str) -> None:
        """Append to the open assistant message, starting one if needed."""
        if not self._assistant_open:
            self._assistant_open = True
            self._answer = ""
            self._answer_start = self._begin_block(chunk).position()
        self._answer += chunk
        # Formatting depends on what follows ("**" opens and closes), so the answer is redone.
        cursor = self.textCursor()
        cursor.setPosition(self._answer_start)
        cursor.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        insert_markdown(cursor, self._answer, self._block_format(self._answer))
        self._scroll_to_end()

    def close_assistant(self) -> None:
        self._assistant_open = False

    def clear_all(self) -> None:
        self.clear()
        self._has_content = False
        self.filled.emit(False)
        self._assistant_open = False
        if self._start is not None:
            self._start.show()

    @property
    def assistant_open(self) -> bool:
        return self._assistant_open

    # ------------------------------------------------------------ internals

    def _end_cursor(self) -> QTextCursor:
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        return cursor

    def _begin_block(self, text: str) -> QTextCursor:
        cursor = self._end_cursor()
        block = self._block_format(text)
        if self._has_content:
            cursor.insertBlock(block)
        else:
            cursor.setBlockFormat(block)
            self._has_content = True
            self.filled.emit(True)
            if self._start is not None:
                self._start.hide()
        return cursor

    def _mark_question(self, cursor: QTextCursor) -> None:
        """Room for the bubble that ``paintEvent`` draws around every line of the question."""
        cursor.setPosition(self._question_start)
        while True:
            block = cursor.blockFormat()
            block.setLeftMargin(12)
            block.setRightMargin(12)
            block.setTopMargin(10)
            block.setBottomMargin(16)
            cursor.setBlockFormat(block)
            cursor.block().setUserState(_QUESTION)
            if not cursor.movePosition(QTextCursor.MoveOperation.NextBlock):
                return

    @staticmethod
    def _block_format(text: str) -> QTextBlockFormat:
        block = QTextBlockFormat()
        block.setLayoutDirection(text_direction(text))
        block.setBottomMargin(6)
        block.setLineHeight(_LINE_HEIGHT, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        return block

    @staticmethod
    def _char_format(color: str) -> QTextCharFormat:
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        if color == USER_COLOR:
            fmt.setForeground(QColor(TEXT))
            fmt.setFontWeight(QFont.Weight.DemiBold)  # a question heads its answer
        return fmt

    def _stay_in_place(self, _low: int, high: int) -> None:
        """Never scroll sideways, not even invisibly.

        Qt counts the indent of a right-to-left list twice, takes the text for wider than the window
        and moves all of it, away from the panels behind it.
        """
        if high:
            self.horizontalScrollBar().setRange(0, 0)

    def _scroll_to_end(self) -> None:
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

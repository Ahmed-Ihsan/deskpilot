"""Read-only conversation view.

All text is inserted with ``QTextCursor.insertText`` (never ``insertHtml``), so model and
user text is never interpreted as markup. Each message is its own block whose layout
direction follows its first strong character, so Arabic and English lines both read
correctly.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QTextBrowser, QWidget

from deskpilot.ui.theme import AMBER, CYAN, GREEN, MUTED, RED, TEXT

from .bidi import is_rtl_text, text_direction
from .richtext import insert_markdown

USER_COLOR = CYAN
ASSISTANT_COLOR = TEXT
OK_COLOR = GREEN
WARN_COLOR = AMBER
ERROR_COLOR = RED
MUTED_COLOR = MUTED
_LINE_HEIGHT = 108  # percent; Arabic marks need the room


class ConversationView(QTextBrowser):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self._has_content = False
        self._assistant_open = False
        self._answer = ""
        self._answer_start = 0
        self._hint = ""

    def set_hint(self, text: str) -> None:
        """What to show while nothing was said yet. (Qt's placeholder draws one line only.)"""
        self._hint = text
        self.viewport().update()

    def content_height(self) -> int:
        """Height that shows the whole conversation without scrolling."""
        return round(self.document().size().height()) if self._has_content else self._hint_rect().height()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        """The height the window gives it, instead of Qt's fixed 192 pixels."""
        return QSize(super().sizeHint().width(), self.minimumHeight())

    def _hint_rect(self) -> QRect:
        area = self.viewport().rect().adjusted(4, 6, -4, 0)
        return self.fontMetrics().boundingRect(area, self._hint_flags(), self._hint)

    def _hint_flags(self) -> int:
        right_to_left = is_rtl_text(self._hint)
        side = Qt.AlignmentFlag.AlignRight if right_to_left else Qt.AlignmentFlag.AlignLeft
        direction = Qt.TextFlag.TextForceRightToLeft if right_to_left else Qt.TextFlag.TextForceLeftToRight
        return (int(side | Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignAbsolute)
                | int(Qt.TextFlag.TextWordWrap) | int(direction))

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().paintEvent(event)
        if not self._has_content and self._hint:
            painter = QPainter(self.viewport())
            painter.setPen(QColor(MUTED))
            painter.drawText(self.viewport().rect().adjusted(4, 6, -4, 0), self._hint_flags(), self._hint)

    # ------------------------------------------------------------ messages

    def add_line(self, text: str, color: str = ASSISTANT_COLOR) -> None:
        """Append a complete message as a new paragraph."""
        self._assistant_open = False
        cursor = self._begin_block(text)
        cursor.insertText(text, self._char_format(color))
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
        self._assistant_open = False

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
        return cursor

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
            fmt.setFontWeight(QFont.Weight.DemiBold)  # a question heads its answer
        return fmt

    def _scroll_to_end(self) -> None:
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

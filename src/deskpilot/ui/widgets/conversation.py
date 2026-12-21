"""Read-only conversation view.

All text is inserted with ``QTextCursor.insertText`` (never ``insertHtml``), so model and
user text is never interpreted as markup. Each message is its own block whose layout
direction follows its first strong character, so Arabic and English lines both read
correctly.
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QTextBrowser, QWidget

from .bidi import text_direction

USER_COLOR = "#8ab4f8"
ASSISTANT_COLOR = "#e8eaed"
OK_COLOR = "#81c995"
WARN_COLOR = "#fdd663"
ERROR_COLOR = "#f28b82"
MUTED_COLOR = "#9aa0a6"


class ConversationView(QTextBrowser):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self._has_content = False
        self._assistant_open = False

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
            cursor = self._begin_block(chunk)
            self._assistant_open = True
        else:
            cursor = self._end_cursor()
        cursor.insertText(chunk, self._char_format(ASSISTANT_COLOR))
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
        block = QTextBlockFormat()
        block.setLayoutDirection(text_direction(text))
        block.setBottomMargin(6)
        if self._has_content:
            cursor.insertBlock(block)
        else:
            cursor.setBlockFormat(block)
            self._has_content = True
        return cursor

    @staticmethod
    def _char_format(color: str) -> QTextCharFormat:
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        return fmt

    def _scroll_to_end(self) -> None:
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

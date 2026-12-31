"""Read-only conversation view.

All text is inserted with ``QTextCursor.insertText`` (never ``insertHtml``), so model and
user text is never interpreted as markup. Each line is a block of its own whose layout
direction follows its words, so Arabic and English lines both read correctly.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager

from PySide6.QtCore import QMimeData, QPoint, QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication, QPainter, QTextBlock, QTextBlockFormat, QTextCursor
from PySide6.QtWidgets import QTextBrowser, QWidget

from deskpilot.ui.theme import AMBER, CYAN, FONT_FAMILIES, GREEN, MUTED, RED, SOFT, TEXT, accent, icon, link_color, px

from .markdown import reads_rtl
from .richtext import (
    CODE,
    CODE_HEADER,
    CODE_LANGUAGE,
    CODE_PADDING,
    CODE_SOURCE,
    INLINE_CODE,
    PLAIN,
    QUESTION,
    QUOTE,
    RULE,
    SOURCES,
    characters,
    insert_markdown,
    paragraph,
)
from .start_view import StartView

USER_COLOR = CYAN
ASSISTANT_COLOR = TEXT
OK_COLOR = GREEN
WARN_COLOR = AMBER
ERROR_COLOR = RED
MUTED_COLOR = MUTED
_CODE_PANEL = QColor(13, 14, 40, 215)
_INLINE_PANEL = QColor(13, 14, 40, 120)
_LINE = QColor(255, 255, 255, 60)
_QUESTION_WIDTH = 0.86  # of the window, so that a long question still looks like one
_ANSWER_TOP, _QUESTION_TOP = 8, 24
_COPIED_MS = 1600
_NEAR_THE_END = 24
_ISOLATES = re.compile("[\u2066-\u2069\u2060]")


class ConversationView(QTextBrowser):
    #: True with the first message, False when the chat is cleared
    filled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.anchorClicked.connect(_open_address)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # everything wraps
        self.horizontalScrollBar().rangeChanged.connect(self._stay_in_place)
        self.document().setDocumentMargin(8)  # room for the bubble of the first question
        self._has_content = False
        #: What was said, to write it again in another size: the method and what it was given.
        self._said: list[tuple[Callable[..., None], tuple]] = []
        self._assistant_open = False
        self._answer = ""
        self._answer_start = 0
        self._answer_top = 0
        self._start: StartView | None = None
        self._bubble = QColor(accent())
        self._bubble.setAlpha(46)
        self._words = {"copy": "Copy", "copied": "Copied", "code": "Code"}
        self._copied: str | None = None  # the code that was just copied
        self._pressed: str | None = None
        self._icons = {"copy": icon("copy", MUTED, 15), "check": icon("check", GREEN, 15)}
        #: Stay at the end while an answer arrives, until the user scrolls away from it.
        self._following = True
        self._changing = False
        self.verticalScrollBar().valueChanged.connect(self._scrolled)

    def set_words(self, copy: str, copied: str, code: str) -> None:
        """What stands above a piece of code."""
        self._words = {"copy": copy, "copied": copied, "code": code}

    def set_start(self, start: StartView) -> None:
        """What to show while nothing was said yet."""
        self._start = start
        start.setParent(self)
        start.setGeometry(self.viewport().geometry())
        start.show()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        with self._keeping_place():
            super().resizeEvent(event)
            if event.size().width() != event.oldSize().width():
                self._indent_questions()
        if self._start is not None:
            self._start.setGeometry(self.viewport().geometry())

    def _indent_questions(self) -> None:
        """Their free side is a share of the width."""
        for block in self._blocks():
            if block.userState() == QUESTION:
                shape = block.blockFormat()
                self._leave_free_side(shape, shape.layoutDirection() == Qt.LayoutDirection.RightToLeft)
                QTextCursor(block).setBlockFormat(shape)

    def _leave_free_side(self, shape: QTextBlockFormat, rtl: bool) -> None:
        free = round(self.viewport().width() * (1 - _QUESTION_WIDTH))
        shape.setLeftMargin(free if rtl else 12)  # Qt does not mirror margins
        shape.setRightMargin(12 if rtl else free)

    def content_height(self) -> int:
        """Height that shows the whole conversation without scrolling."""
        return round(self.document().size().height()) if self._has_content else 0

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        """The height the window gives it, instead of Qt's fixed 192 pixels."""
        return QSize(super().sizeHint().width(), self.minimumHeight())

    # ------------------------------------------------------------ drawing

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        """What the document cannot draw itself: round panels, the bar of a quote, thin rules."""
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        top = self.verticalScrollBar().value()
        painter.translate(0, -top)
        shown = QRectF(0, top, self.viewport().width(), self.viewport().height())
        shapes = [(area, color, 11) for area, color in self._panels()] + self._marks()
        for area, color, radius in shapes:
            if area.intersects(shown):
                painter.setBrush(color)
                painter.drawRoundedRect(area, radius, radius)
        for area, block in self._code_panels():
            if area.intersects(shown):
                self._paint_code_header(painter, area, block)
        painter.end()
        super().paintEvent(event)

    def _paint_code_header(self, painter: QPainter, area: QRectF, block: QTextBlock) -> None:
        source = block.blockFormat().property(CODE_SOURCE)
        done = source == self._copied
        button = self._copy_button(area)
        middle = Qt.AlignmentFlag.AlignVCenter
        font = QFont(FONT_FAMILIES)
        font.setPixelSize(px(12))
        painter.save()
        painter.setFont(font)
        painter.fillRect(QRectF(area.left(), area.top() + px(CODE_HEADER) - 1, area.width(), 1), QColor(255, 255, 255, 26))
        if source == self._pressed:
            painter.setBrush(QColor(255, 255, 255, 30))
            painter.drawRoundedRect(button.adjusted(0, 3, 0, -4), 6, 6)
        painter.setPen(QColor(MUTED))
        painter.drawText(area.adjusted(12, 0, 0, px(CODE_HEADER) - 1 - area.height()), Qt.AlignmentFlag.AlignLeft | middle,
                         block.blockFormat().property(CODE_LANGUAGE) or self._words["code"])
        painter.setPen(QColor(GREEN if done else MUTED))
        painter.drawText(button.adjusted(0, 0, -px(29), -1), Qt.AlignmentFlag.AlignRight | middle,
                         self._words["copied" if done else "copy"])
        pixmap = self._icons["check" if done else "copy"].pixmap(QSize(px(15), px(15)), self.devicePixelRatioF())
        painter.drawPixmap(QPointF(button.right() - px(23), button.center().y() - px(8)), pixmap)
        painter.restore()

    @staticmethod
    def _copy_button(panel: QRectF) -> QRectF:
        return QRectF(panel.right() - px(90) - 4, panel.top(), px(90), px(CODE_HEADER))

    def _blocks(self) -> Iterator[QTextBlock]:
        block = self.document().begin()
        while block.isValid():
            yield block
            block = block.next()

    def _area(self, block: QTextBlock) -> QRectF:
        """Where the lines of ``block`` are, also inside a table."""
        return self.document().documentLayout().blockBoundingRect(block)

    def _lines(self, block: QTextBlock) -> QRectF:
        """What the words of ``block`` really cover."""
        layout = block.layout()
        covered = QRectF()
        for number in range(layout.lineCount()):
            covered = covered.united(layout.lineAt(number).naturalTextRect())
        return covered.translated(self._area(block).topLeft())

    def _panels(self) -> list[tuple[QRectF, QColor]]:
        """The bubbles of the questions and the panels of code."""
        found = [(self._lines(block).adjusted(-12, -6, 12, 7), self._bubble)
                 for block in self._blocks() if block.userState() == QUESTION]
        return found + [(area, _CODE_PANEL) for area, _ in self._code_panels()]

    def _code_panels(self) -> list[tuple[QRectF, QTextBlock]]:
        """One panel for all lines of a piece of code, with the first of them."""
        found: list[tuple[QRectF, QTextBlock]] = []
        for block in self._blocks():
            if block.userState() != CODE:
                continue
            lines = self._area(block)
            area = QRectF(2, lines.top(), self.viewport().width() - 4, lines.height() + px(CODE_PADDING))
            if block.blockFormat().hasProperty(CODE_SOURCE):
                found.append((area.adjusted(0, -px(CODE_HEADER) - 6, 0, 0), block))
            elif found:
                found[-1] = (found[-1][0].united(area), found[-1][1])
        return found

    def _marks(self) -> list[tuple[QRectF, QColor, float]]:
        """The bars of quotes, the rules, and the ground of code inside sentences."""
        found: list[tuple[QRectF, QColor, float]] = []
        width, before, bar = self.viewport().width(), PLAIN, QColor(accent())
        quote_bar = QRectF()
        for block in self._blocks():
            state, area = block.userState(), self._area(block)
            if state == QUOTE:
                rtl = block.blockFormat().layoutDirection() == Qt.LayoutDirection.RightToLeft
                line = QRectF(width - 11 if rtl else 8, area.top() + 2, 3, area.height() - 2)
                if before == QUOTE and quote_bar.left() == line.left():
                    found.remove((quote_bar, bar, 1.5))
                    line = quote_bar.united(line)
                quote_bar = line
                found.append((line, bar, 1.5))
            elif state in (RULE, SOURCES):
                # The line of a rule is flat, and Qt puts the top of its letters above it.
                y = area.top() - block.layout().lineAt(0).y() if state == RULE else area.top() - 9
                found.append((QRectF(8, y, width - 16, 1), _LINE, 0))
            found += [(ground, _INLINE_PANEL, 5) for ground in self._inline_code(block, area)]
            before = state
        return found

    @staticmethod
    def _inline_code(block: QTextBlock, area: QRectF) -> Iterator[QRectF]:
        pieces = block.begin()
        while not pieces.atEnd():
            piece = pieces.fragment()
            pieces += 1
            if not piece.charFormat().hasProperty(INLINE_CODE):
                continue
            begin = piece.position() - block.position()
            follows = block.text()[begin + piece.length():].lstrip("\u2069")[:1]
            edge = 3 if not follows.strip() else 1  # a full stop stands close to the letters
            for number in range(block.layout().lineCount()):
                line = block.layout().lineAt(number)
                low = max(begin, line.textStart())
                high = min(begin + piece.length(), line.textStart() + line.textLength())
                if low >= high:
                    continue
                covered = QRectF()
                for run in line.glyphRuns(low, high - low):
                    covered = covered.united(run.boundingRect())
                if not covered.isEmpty():
                    middle = line.y() + line.ascent() - px(9) / 2
                    high_side = px(20)
                    yield QRectF(covered.left() - edge, middle - high_side / 2 + 0.5, covered.width() + 2 * edge,
                                 high_side).translated(area.topLeft())

    # ------------------------------------------------------------ the mouse

    def _code_at(self, point: QPointF) -> str | None:
        """The code whose copy button is at ``point`` of the viewport."""
        point = point + QPointF(0, self.verticalScrollBar().value())
        for area, block in self._code_panels():
            if self._copy_button(area).contains(point):
                return block.blockFormat().property(CODE_SOURCE)
        return None

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._pressed = self._code_at(event.position()) if event.button() == Qt.MouseButton.LeftButton else None
        if self._pressed is None:
            super().mousePressEvent(event)
        self.viewport().update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override
        pressed, self._pressed = self._pressed, None
        if pressed is None:
            super().mouseReleaseEvent(event)
        elif self._code_at(event.position()) == pressed:
            QGuiApplication.clipboard().setText(pressed)
            self._copied = pressed
            QTimer.singleShot(_COPIED_MS, self, self._forget_copied)
        self.viewport().update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._pressed is None:
            super().mouseMoveEvent(event)
        if self._code_at(event.position()) is not None:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        elif not self.anchorAt(event.position().toPoint()):
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor)

    def _forget_copied(self) -> None:
        self._copied = None
        self.viewport().update()

    def createMimeDataFromSelection(self) -> QMimeData:  # noqa: N802 - Qt override
        """Without the invisible marks around code, which break a command that is pasted."""
        data = super().createMimeDataFromSelection()
        text = data.text()
        if not any("\u0590" <= sign <= "\u08ff" for sign in text):
            data.setText(_ISOLATES.sub("", text))
        return data

    # ------------------------------------------------------------ messages

    def add_line(self, text: str, color: str = ASSISTANT_COLOR) -> None:
        """Append a complete message as a new paragraph."""
        self.close_assistant()
        self._said.append((self.add_line, (text, color)))
        if color in (USER_COLOR, ERROR_COLOR):
            self._following = True
        question, rtl = color == USER_COLOR, reads_rtl(text)
        shape = paragraph(rtl, bottom=6)
        if question:
            shape.setTopMargin(_QUESTION_TOP if self._has_content else 6)
            shape.setBottomMargin(16)
            self._leave_free_side(shape, rtl)
        with self._keeping_place():
            cursor = self._begin_block()
            cursor.setBlockFormat(shape)
            block = cursor.block()
            cursor.insertText(text, characters(TEXT if question else color))
            while block.isValid():
                block.setUserState(QUESTION if question else PLAIN)
                block = block.next()

    def add_answer(self, text: str) -> None:
        """Append an answer that arrived in one piece."""
        self.close_assistant()
        self.append_assistant(text)
        self.close_assistant()

    def add_sources(self, title: str, sources: Sequence[str], links: Sequence[str] = ()) -> None:
        """Where the answer above comes from, one source to a line. ``links``: a web address or "" for each."""
        self.close_assistant()
        self._said.append((self.add_sources, (title, sources, links)))
        with self._keeping_place():
            for number, text in enumerate([title, *sources]):
                cursor = self._begin_block()
                cursor.setBlockFormat(paragraph(reads_rtl(text), 0 if number else 20, 2))
                cursor.block().setUserState(PLAIN if number else SOURCES)
                style = characters(SOFT if number else TEXT, 13)
                if not number:
                    style.setFontWeight(QFont.Weight.DemiBold)
                link = links[number - 1] if 0 < number <= len(links) else ""
                if link.startswith(("https://", "http://")):
                    style.setAnchor(True)
                    style.setAnchorHref(link)
                    style.setToolTip(html.escape(link))
                    style.setForeground(QColor(link_color()))
                    style.setFontUnderline(True)
                cursor.insertText(text, style)

    def append_assistant(self, chunk: str) -> None:
        """Append to the open assistant message, starting one if needed."""
        if not self._assistant_open:
            self._answer = ""
            self._answer_top = _ANSWER_TOP if self._has_content else 0
            with self._keeping_place():
                self._answer_start = self._begin_block().position()
            self._assistant_open = True
        self._answer += chunk
        self._write_answer(finished=False)

    def close_assistant(self) -> None:
        if self._assistant_open:
            self._assistant_open = False
            self._said.append((self.add_answer, (self._answer,)))
            self._write_answer(finished=True)  # with what was held back

    def _write_answer(self, finished: bool) -> None:
        # Formatting depends on what follows ("**" opens and closes), so the answer is redone.
        with self._keeping_place():
            cursor = self.textCursor()
            cursor.setPosition(self._answer_start)
            cursor.beginEditBlock()
            cursor.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
            cursor.removeSelectedText()
            insert_markdown(cursor, self._answer, self._answer_top, finished)
            cursor.endEditBlock()

    def write_again(self) -> None:
        """Everything that was said, in the text size chosen now."""
        if not self._has_content:
            return
        said, self._said = self._said, []
        unfinished = self._answer if self._assistant_open else None
        self._assistant_open = self._has_content = False
        self.clear()
        for write, words in said:
            write(*words)
        if unfinished is not None:
            self.append_assistant(unfinished)

    @contextmanager
    def keeping_words(self) -> Iterator[None]:
        """While text and width change: the words at the top stay there, or the end stays in sight."""
        bar, following = self.verticalScrollBar(), self._following
        top = self.cursorForPosition(QPoint(self.viewport().width() // 2, 0)).position()
        self._changing = True
        self.setUpdatesEnabled(False)
        try:
            yield
        finally:
            self._following = following
            if following:
                bar.setValue(bar.maximum())
            else:
                cursor = self.textCursor()
                cursor.setPosition(min(top, self.document().characterCount() - 1))
                bar.setValue(bar.value() + self.cursorRect(cursor).top())
            self._changing = False
            self.setUpdatesEnabled(True)

    def clear_all(self) -> None:
        self._assistant_open = False
        self._said = []
        self.clear()
        self._has_content = False
        self._following = True
        self.filled.emit(False)
        if self._start is not None:
            self._start.show()

    @property
    def assistant_open(self) -> bool:
        return self._assistant_open

    # ------------------------------------------------------------ internals

    def _begin_block(self) -> QTextCursor:
        """A cursor in a new, empty block at the end."""
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if self._has_content:
            cursor.insertBlock(paragraph(False), characters())
        else:
            self._has_content = True
            self.filled.emit(True)
            if self._start is not None:
                self._start.hide()
        cursor.block().setUserState(PLAIN)
        return cursor

    @contextmanager
    def _keeping_place(self) -> Iterator[None]:
        """While the text changes: stay at the end, or where the user is reading."""
        bar = self.verticalScrollBar()
        place, before, self._changing = bar.value(), self._changing, True
        try:
            yield
        finally:
            bar.setValue(bar.maximum() if self._following else place)
            self._changing = before

    def _scrolled(self, value: int) -> None:
        if not self._changing:
            self._following = value >= self.verticalScrollBar().maximum() - _NEAR_THE_END

    def _stay_in_place(self, _low: int, high: int) -> None:
        """Never scroll sideways, not even invisibly.

        Qt counts the indent of a right-to-left list twice, takes the text for wider than the window
        and moves all of it, away from the panels behind it.
        """
        if high:
            self.horizontalScrollBar().setRange(0, 0)


def _open_address(address: QUrl) -> None:
    if address.scheme() in ("http", "https"):
        QDesktopServices.openUrl(address)

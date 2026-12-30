"""The markdown that the models write, as text with formats.

Nothing is ever parsed as HTML: every character is inserted with a plain ``QTextCursor``. What the
document cannot draw itself (round panels, bars, rules) is only marked here, with the ``userState``
of a block or a property of its format, and painted by the view.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
    QTextFrameFormat,
    QTextLength,
    QTextTable,
    QTextTableCell,
    QTextTableCellFormat,
    QTextTableFormat,
)

from deskpilot.ui.theme import FONT_FAMILIES, MONO_FAMILIES, MUTED, SOFT, TEXT, link_color, px

from .markdown import Code, Line, Rule, Span, Table, parse, reads_rtl, spans

#: ``userState`` of a block; the view draws what belongs to it.
PLAIN, CODE, QUESTION, QUOTE, RULE, SOURCES = -1, 1, 2, 3, 4, 5
#: On the first line of a piece of code: what it says, and its language.
CODE_SOURCE = QTextFormat.Property.UserProperty.value + 1
CODE_LANGUAGE = CODE_SOURCE + 1
#: On the characters of code inside a sentence.
INLINE_CODE = CODE_SOURCE + 2

# All pixels are those of the usual text size; ``px`` turns them into the chosen one.
LINE_HEIGHT = 112  # percent; Arabic marks need the room
BODY_SIZE = 15
_HEADING_SIZES = {1: 20, 2: 19}
_SMALL_HEADING = 16
_CODE_SIZE, _CODE_LINE = 13, 21
CODE_HEADER = 30  # pixels above the first line, for the language and the copy button
CODE_PADDING = 12
_BULLET_COLUMN, _NUMBER_COLUMN = 17, 25
_QUOTE_INDENT = 14
#: Pixels: the usual width of a table, the edges of a cell, and what is long enough to be wrapped.
_TABLE_WIDTH, _CELL_EDGES, _LONG_WORD, _LONG_CELL = 456, 15, 84, 260
_BELOW_TABLE = 12
_BOLDER = 1.1
_LINE = QColor(255, 255, 255, 52)
_LRI, _PDI = "\u2066", "\u2069"

_FIXED = QTextBlockFormat.LineHeightTypes.FixedHeight.value
_PROPORTIONAL = QTextBlockFormat.LineHeightTypes.ProportionalHeight.value
_RTL, _LTR = Qt.LayoutDirection.RightToLeft, Qt.LayoutDirection.LeftToRight


def insert_markdown(cursor: QTextCursor, text: str, top: float = 0, finished: bool = True) -> None:
    """Insert ``text`` at ``cursor``, whose current block must be empty; ``top`` is the space above it."""
    writer = _Writer(cursor, top)
    for block in parse(text, finished):
        writer.write(block)
    writer.end()


def paragraph(rtl: bool, top: float = 0, bottom: float = 9) -> QTextBlockFormat:
    block = QTextBlockFormat()
    block.setLayoutDirection(_RTL if rtl else _LTR)
    block.setTopMargin(top)
    block.setBottomMargin(bottom)
    block.setLineHeight(LINE_HEIGHT, _PROPORTIONAL)
    return block


def characters(color: str = TEXT, size: float = BODY_SIZE) -> QTextCharFormat:
    plain = QTextCharFormat()
    plain.setForeground(QColor(color))
    plain.setProperty(QTextFormat.Property.FontPixelSize, px(size))
    return plain


def insert_spans(cursor: QTextCursor, text: str, plain: QTextCharFormat, rtl: bool) -> None:
    pieces = spans(text)
    wide = QTextCharFormat(plain)  # the space next to code, whose ground is wider than its letters
    wide.setFontWordSpacing(px(4))
    for number, span in enumerate(pieces):
        around = [pieces[i].code for i in (number - 1, number + 1) if 0 <= i < len(pieces)]
        if not span.code and not span.link and any(around):
            before = number > 0 and pieces[number - 1].code and span.text.startswith(" ")
            after = number + 1 < len(pieces) and pieces[number + 1].code and span.text.endswith(" ")
            words = span.text[before:len(span.text) - after if len(span.text) > 1 else None]
            cursor.insertText(" " if before else "", wide)
            cursor.insertText(words, _styled(plain, span))
            cursor.insertText(" " if after and len(span.text) > 1 else "", wide)
            continue
        # Code and addresses keep their order inside an Arabic line.
        apart = rtl and (span.code or span.link == span.text != "")
        if apart:
            cursor.insertText(_LRI, plain)
        cursor.insertText(span.text, _styled(plain, span))
        if apart:
            cursor.insertText(_PDI, plain)


def _styled(plain: QTextCharFormat, span: Span) -> QTextCharFormat:
    style = QTextCharFormat(plain)
    if span.bold:
        style.setFontWeight(QFont.Weight.Bold)
    if span.aside or span.source:  # Arabic has no italics, so an aside is quieter instead
        style.setForeground(QColor(MUTED))
    if span.struck:
        style.setFontStrikeOut(True)
        style.setForeground(QColor(MUTED))
    if span.link:
        style.setAnchor(True)
        style.setAnchorHref(span.link)
        style.setToolTip(span.link)
        style.setForeground(QColor(link_color()))
        style.setFontUnderline(True)
    if span.code:
        style.setFontFamilies(MONO_FAMILIES)
        style.setProperty(QTextFormat.Property.FontPixelSize,
                          max(px(_CODE_SIZE), plain.intProperty(QTextFormat.Property.FontPixelSize) - px(2)))
        style.setProperty(INLINE_CODE, True)
    return style


class _Writer:
    def __init__(self, cursor: QTextCursor, top: float) -> None:
        self._cursor = cursor
        self._top = top
        self._empty = True  # the current block has nothing in it yet
        self._first = True
        self._last: Line | Code | Table | Rule | None = None
        self._table: QTextTable | None = None  # the one that was written last

    def write(self, block: Line | Code | Table | Rule) -> None:
        match block:
            case Line():
                self._write_line(block)
            case Code():
                self._write_code(block)
            case Table():
                self._write_table(block)
            case Rule():
                shape = paragraph(False, 8, 14)
                shape.setLineHeight(1, _FIXED)
                self._start(shape, RULE)
        self._last, self._first = block, False

    def end(self) -> None:
        if self._empty and not self._first:  # Qt keeps a block below a table
            self._hide_block()

    def _start(self, block: QTextBlockFormat, state: int = PLAIN) -> None:
        if self._first:
            block.setTopMargin(block.topMargin() + self._top)
        if self._empty:
            self._cursor.setBlockFormat(block)
            if isinstance(self._last, Table):  # Qt ignores the space above a block that follows a table
                shape = self._table.format()
                shape.setBottomMargin(max(_BELOW_TABLE, block.topMargin()))
                self._table.setFormat(shape)
        else:
            self._cursor.insertBlock(block)
        self._cursor.block().setUserState(state)
        self._empty = False

    def _hide_block(self) -> None:
        nothing = QTextBlockFormat()
        nothing.setLineHeight(1, _FIXED)
        self._cursor.setBlockFormat(nothing)
        self._cursor.block().setUserState(PLAIN)

    def _write_line(self, line: Line) -> None:
        plain = characters(SOFT if line.quoted else TEXT)
        block = paragraph(line.rtl)
        begin = 0.0  # where the text begins, from the side it is read from
        if line.heading:
            plain.setFontWeight(QFont.Weight.Bold)
            plain.setProperty(QTextFormat.Property.FontPixelSize, px(_HEADING_SIZES.get(line.heading, _SMALL_HEADING)))
            block.setTopMargin(0 if self._first else 18 if line.heading < 3 else 15)
            block.setBottomMargin(5)
        after = self._last if isinstance(self._last, Line) else None
        if after and after.depth and not line.depth and not line.heading:
            block.setTopMargin(11)
        if line.quoted:
            begin = px(_QUOTE_INDENT)
            block.setBottomMargin(3)
        elif after and after.quoted:
            block.setTopMargin(max(12, block.topMargin()))
        mark = QTextCharFormat(plain)
        if line.depth:
            column = px(_BULLET_COLUMN if line.mark == "•" else _NUMBER_COLUMN)
            wide = QFontMetricsF(_font(plain)).horizontalAdvance(line.mark)
            begin += px(_NUMBER_COLUMN) * (line.depth - 1) + max(column, wide + 5)
            block.setTextIndent(-max(column, wide + 5))
            block.setBottomMargin(4)
            mark.setForeground(QColor(link_color()))
        # Qt does not mirror margins.
        if line.rtl:
            block.setRightMargin(begin)
        else:
            block.setLeftMargin(begin)
        self._start(block, QUOTE if line.quoted else PLAIN)
        if line.depth:
            self._cursor.insertText(line.mark, mark)
            gap = QTextCharFormat(plain)  # the space fills the column of the marks
            gap.setFontWordSpacing(-block.textIndent() - wide - QFontMetricsF(_font(plain)).horizontalAdvance(" "))
            self._cursor.insertText(" ", gap)
        insert_spans(self._cursor, line.text, plain, line.rtl)

    def _write_code(self, code: Code) -> None:
        plain = characters(size=_CODE_SIZE)
        plain.setFontFamilies(MONO_FAMILIES)
        lines = code.source.split("\n")
        for number, text in enumerate(lines):
            block = paragraph(False, 0, 0)
            block.setLineHeight(px(_CODE_LINE), _FIXED)  # else a line with Arabic in it stands out
            block.setLeftMargin(12)
            block.setRightMargin(12)
            if number == 0:
                block.setTopMargin(px(CODE_HEADER) + 6 + (4 if self._first else 14))
                block.setProperty(CODE_SOURCE, code.source)
                block.setProperty(CODE_LANGUAGE, code.language)
            if number == len(lines) - 1:
                block.setBottomMargin(px(CODE_PADDING) + 12)
            self._start(block, CODE)
            self._first = False
            self._cursor.insertText(text, plain)

    def _write_table(self, table: Table) -> None:
        if self._empty:
            self._hide_block()
        shape = QTextTableFormat()
        shape.setWidth(QTextLength(QTextLength.Type.PercentageLength, 100))
        shape.setBorder(0)
        shape.setBorderCollapse(True)
        shape.setCellSpacing(0)
        shape.setTopMargin(4 + (self._top if self._first else 0))
        shape.setBottomMargin(_BELOW_TABLE)
        shape.setHeaderRowCount(1)
        widths = _columns(table)
        # Qt places the first column at the left in every direction.
        places = range(len(widths))[::-1] if table.rtl else range(len(widths))
        shape.setColumnWidthConstraints([widths[column] for column in places])
        made: QTextTable = self._cursor.insertTable(len(table.rows), len(table.sides), shape)
        for row, cells in enumerate(table.rows):
            for place, column in enumerate(places):
                self._write_cell(made.cellAt(row, place), table, row, column, cells[column])
        self._cursor.setPosition(made.lastPosition() + 1)
        self._table = made
        self._empty = True

    def _write_cell(self, cell: QTextTableCell, table: Table, row: int, column: int, words: str) -> None:
        edge = QTextTableCellFormat()
        edge.setPadding(6)
        if row < len(table.rows) - 1:
            edge.setBottomBorder(1)
            edge.setBottomBorderStyle(QTextFrameFormat.BorderStyle.BorderStyle_Solid)
            edge.setBottomBorderBrush(QBrush(_LINE))
        cell.setFormat(edge)
        rtl = reads_rtl(words, table.rtl)
        block = paragraph(rtl, bottom=0)
        side = table.sides[column] or ("right" if table.rtl else "left")
        block.setAlignment({"left": Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute,
                            "right": Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute,
                            "center": Qt.AlignmentFlag.AlignHCenter}[side])
        plain = characters(link_color() if row == 0 else TEXT, BODY_SIZE - 1)
        if row == 0:
            plain.setFontWeight(QFont.Weight.DemiBold)
        cursor = cell.firstCursorPosition()
        cursor.setBlockFormat(block)
        insert_spans(cursor, words, plain, rtl)


def _columns(table: Table) -> list[QTextLength]:
    """Shares of the width: first room for the words of every column, then the rest by how much it says.

    With fixed shares no column is pushed out of the window; what is longer than its cell wraps.
    """
    metrics = QFontMetricsF(_font(characters(size=BODY_SIZE - 1)))
    needed, wanted = [], []
    for column in zip(*table.rows, strict=True):
        texts = ["".join(span.text for span in spans(cell)) for cell in column]
        wide = [metrics.horizontalAdvance(text) for text in texts]
        words = [metrics.horizontalAdvance(word) for text in texts for word in text.split()]
        words += [_BOLDER * metrics.horizontalAdvance(word) for word in texts[0].split()]
        needed.append(min(max(words, default=0), px(_LONG_WORD)) + _CELL_EDGES)
        wanted.append(max(needed[-1], min(max(wide), px(_LONG_CELL)) + _CELL_EDGES))
    rest = max(0, px(_TABLE_WIDTH) - sum(needed))
    more = sum(wanted) - sum(needed)
    widths = [low + (rest * (high - low) / more if more else rest / len(needed))
              for low, high in zip(needed, wanted, strict=True)]
    return [QTextLength(QTextLength.Type.PercentageLength, 100 * width / sum(widths)) for width in widths]


def _font(style: QTextCharFormat) -> QFont:
    font = QFont(FONT_FAMILIES)
    font.setPixelSize(style.intProperty(QTextFormat.Property.FontPixelSize))
    if style.hasProperty(QTextFormat.Property.FontWeight):
        font.setWeight(QFont.Weight(style.fontWeight()))
    return font

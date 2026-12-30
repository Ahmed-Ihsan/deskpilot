"""The little markdown that the models write, as text with formats.

Nothing is ever parsed as HTML: every character is inserted with a plain ``QTextCursor``, and only
bold, code, headings and lists change how it looks.
"""

from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QTextBlockFormat, QTextCharFormat, QTextCursor

from deskpilot.core.formulas import readable
from deskpilot.ui.theme import MONO_FAMILIES, MUTED, TEXT

from .bidi import text_direction

_INLINE = re.compile(r"(\*\*[^*\n]+\*\*|`[^`\n]+`|(?<![\w*])\*[^\s*](?:[^*\n]*[^\s*])?\*(?![\w*]))")
_BULLET = re.compile(r"^(\s*)(?:[-*•]\s+|(\d+)[.)]\s+)(.*)$")
_HEADING = re.compile(r"^#{1,6}\s+(.*)$")
#: A source mark like [B] on a line of its own belongs to the sentence before it.
_LONE_CITATION = re.compile(r"(?<=\S)\s*\n\s*(?=(?:\[[A-Z]\d?\][\s,.،]*)+(?:\n|$))")
#: ``userState`` of a block: ordinary text, or a line of code (its panel is drawn by the view).
PLAIN, CODE = -1, 1
_CODE_BACKGROUND = QColor(255, 255, 255, 28)
_INDENT = 16


def insert_markdown(cursor: QTextCursor, text: str, first_block: QTextBlockFormat) -> None:
    """Insert ``text`` at ``cursor``, whose current block takes ``first_block`` for its first line."""
    text = readable(_LONE_CITATION.sub(" ", text))
    in_code, started, code_before, after_code = False, False, False, False
    for line in text.strip("\n").split("\n"):
        if line.lstrip().startswith("```"):
            in_code, code_before = not in_code, False
            after_code = not in_code
            continue
        block = QTextBlockFormat(first_block)
        plain = QTextCharFormat()
        plain.setForeground(QColor(TEXT))
        if in_code:
            block.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            block.setLeftMargin(12)
            block.setRightMargin(12)
            block.setTopMargin(0 if code_before else 10)
            block.setBottomMargin(0)
            _start(cursor, block, started, CODE)
            code_before = True
            cursor.insertText(line or " ", _code(plain, background=False))
            started = True
            continue
        if not line.strip():
            continue  # paragraphs are kept apart by their margin
        depth = 0
        if after_code:
            block.setTopMargin(14)
            after_code = False
        if heading := _HEADING.match(line):
            line = heading[1].replace("**", "")
            plain.setFontWeight(QFont.Weight.Bold)
        elif bullet := _BULLET.match(line):
            depth = 1 + len(bullet[1]) // 2
            block.setTextIndent(-_INDENT)
            block.setBottomMargin(3)
            line = f"{bullet[2] + '.' if bullet[2] else '•'} {bullet[3]}"
        direction = text_direction(line.lstrip("•*`0123456789. "))
        block.setLayoutDirection(direction)
        if depth:  # Qt does not mirror margins
            margin = _INDENT * depth
            if direction is Qt.LayoutDirection.RightToLeft:
                block.setRightMargin(margin)
            else:
                block.setLeftMargin(margin)
        _start(cursor, block, started)
        _insert_inline(cursor, line, plain)
        started = True


def _start(cursor: QTextCursor, block: QTextBlockFormat, started: bool, state: int = PLAIN) -> None:
    if started:
        cursor.insertBlock(block)
    else:
        cursor.setBlockFormat(block)
    cursor.block().setUserState(state)


def _insert_inline(cursor: QTextCursor, line: str, plain: QTextCharFormat) -> None:
    for piece in _INLINE.split(line):
        if piece.startswith("**") and piece.endswith("**") and len(piece) > 4:
            bold = QTextCharFormat(plain)
            bold.setFontWeight(QFont.Weight.Bold)
            inner = piece[2:-2]
            is_code = len(inner) > 2 and inner[0] == inner[-1] == "`"
            cursor.insertText(inner[1:-1] if is_code else inner, _code(bold) if is_code else bold)
        elif piece.startswith("`") and piece.endswith("`") and len(piece) > 2:
            cursor.insertText(piece[1:-1], _code(plain))
        elif len(piece) > 2 and piece[0] == piece[-1] == "*" and _INLINE.fullmatch(piece):
            aside = QTextCharFormat(plain)  # Arabic has no italics, so an aside is quieter instead
            aside.setForeground(QColor(MUTED))
            cursor.insertText(piece[1:-1], aside)
        elif piece:
            cursor.insertText(piece, plain)


def _code(base: QTextCharFormat, background: bool = True) -> QTextCharFormat:
    code = QTextCharFormat(base)
    code.setFontFamilies(MONO_FAMILIES)
    if background:
        code.setBackground(_CODE_BACKGROUND)
    return code

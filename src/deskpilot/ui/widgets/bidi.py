"""Text-direction helper shared by the popup widgets."""

from __future__ import annotations

import re
import unicodedata

from PySide6.QtCore import Qt


#: Isolated pieces, such as formulas, say nothing about the line around them.
_ISOLATED = re.compile("[\u2066-\u2068][^\u2069]*\u2069")


def is_rtl_text(text: str) -> bool:
    """True when the first strongly-directional character is right-to-left.

    Leading digits, punctuation, emoji and whitespace are skipped so that a line like
    "🎤 ماذا يعني" is still treated as RTL.
    """
    for ch in _ISOLATED.sub("", text):
        kind = unicodedata.bidirectional(ch)
        if kind in ("R", "AL"):
            return True
        if kind == "L":
            return False
    return False


def text_direction(text: str) -> Qt.LayoutDirection:
    return Qt.LayoutDirection.RightToLeft if is_rtl_text(text) else Qt.LayoutDirection.LeftToRight

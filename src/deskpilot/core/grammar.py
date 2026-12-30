"""One text for a woman or a man, told by Luna or by Leo.

Arabic changes with who is addressed and who speaks. Instead of four copies, a text marks the places:
``⟨to her|to him⟩`` depends on the user, ``⟪she|he⟫`` on the companion.
"""

from __future__ import annotations

import re
from typing import Literal

#: "f" a woman, "m" a man
Gender = Literal["f", "m"]

_USER = re.compile("⟨([^|⟩]*)\\|([^⟩]*)⟩")
_COMPANION = re.compile("⟪([^|⟫]*)\\|([^⟫]*)⟫")


def speak(text: str, address: Gender = "f", companion: Gender = "f") -> str:
    """``text`` with every mark replaced by the form that fits."""
    # The user first: a form of the companion can hold words for the user, never the other way round.
    for marks, gender in ((_USER, address), (_COMPANION, companion)):
        text = marks.sub(lambda found, g=gender: found[1 if g == "f" else 2], text)
    return text

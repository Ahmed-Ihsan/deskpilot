"""The screens one ask-mode conversation is about.

Each question captures the screen. If it is still the same screen, the saved copy is refreshed;
if the user moved on, the new screen becomes current and the previous one is kept, so "which item
caused it?" still works after switching to another window. Everything stays in memory, is never
written to disk, and earlier screens expire when the chat goes quiet.
"""

from __future__ import annotations

from dataclasses import dataclass

from deskpilot.core.coords import changed_share
from deskpilot.core.window_memory import Note, is_private
from deskpilot.platform.base import Frame

#: Screens kept, the current one included: enough for "terminal, editor, browser".
MAX_SCREENS = 3
#: Below this share of surviving text lines the window shows something else.
_SAME_TEXT_SHARE = 0.5
#: Image rule for windows without text (browsers): small changes are the same screen.
_NEW_IMAGE_SHARE = 0.05
#: Earlier screens are dropped after this long without a question.
IDLE_SECONDS = 600.0


@dataclass(frozen=True)
class ScreenView:
    number: int
    frame: Frame
    #: formatted window text ("" when the app exposes none)
    text: str = ""
    app: str = ""
    title: str = ""


@dataclass(frozen=True)
class Exchange:
    """One finished question and answer, and the screen it was asked on (None: no capture)."""

    question: str
    answer: str
    screen: int | None = None
    #: the same exchange in the window memory, so it is not sent twice
    note: Note | None = None
    #: the answer may repeat something from a private window, such as a password manager
    private: bool = False


class ScreenSession:
    def __init__(self) -> None:
        self._screens: list[ScreenView] = []  # oldest first; the last one is current
        self._count = 0
        self._last_seen = 0.0
        self.history: list[Exchange] = []

    @property
    def current(self) -> ScreenView | None:
        return self._screens[-1] if self._screens else None

    @property
    def earlier(self) -> list[ScreenView]:
        """The kept screens the user has left, oldest first."""
        return self._screens[:-1]

    @property
    def holds_private(self) -> bool:
        """A local answer given now could repeat something from a private window."""
        return any(is_private(s.app) for s in self._screens) or any(e.private for e in self.history)

    def observe(self, frame: Frame, text: str, app: str, title: str, now: float) -> ScreenView:
        """Record what is on the desktop for the next question and make it current."""
        if now - self._last_seen > IDLE_SECONDS:
            self._screens.clear()
        self._last_seen = now
        known = next((s for s in reversed(self._screens) if _same_screen(s, frame, text, app)), None)
        if known is not None:
            self._screens.remove(known)
            number = known.number
        else:
            self._count += 1
            number = self._count
        view = ScreenView(number, frame, text, app, title)
        self._screens = [*self._screens, view][-MAX_SCREENS:]
        return view

    def remember(self, question: str, answer: str, screen: ScreenView | None, keep: int,
                 note: Note | None = None, private: bool = False) -> None:
        self.history.append(Exchange(question, answer, screen.number if screen else None, note, private))
        self.history = self.history[-keep:] if keep > 0 else []

    def copy(self) -> ScreenSession:
        """An independent copy, to work out the next prompt without asking anything yet."""
        twin = ScreenSession()
        twin._screens, twin._count, twin._last_seen = list(self._screens), self._count, self._last_seen
        twin.history = list(self.history)
        return twin

    def clear(self) -> None:
        self._screens.clear()
        self.history.clear()
        self._count = 0


def _same_screen(saved: ScreenView, frame: Frame, text: str, app: str) -> bool:
    if saved.app != app or bool(saved.text) != bool(text):
        return False
    if text:
        # Two documents in one editor look alike as images (0.6% of a thumbnail), so text decides.
        old = _content_lines(saved.text)
        return not old or len(old & _content_lines(text)) / len(old) >= _SAME_TEXT_SHARE
    return changed_share(saved.frame, frame) < _NEW_IMAGE_SHARE


def _content_lines(text: str) -> set[str]:
    skip = ("Application: ", "Window title: ", "Text:", "Controls: ")
    return {line.strip() for line in text.splitlines() if line.strip() and not line.startswith(skip)}

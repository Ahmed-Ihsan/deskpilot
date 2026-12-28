"""What was said about each window in earlier chats.

A note is one question and answer, filed under the application and window title it was about.
Coming back to a window later, in a new chat, brings its notes back. Notes are text only: no
screenshot and no window text is ever stored, only a hash that tells whether the window's
content changed since. The notes stay in memory unless a store is given.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

log = logging.getLogger(__name__)

MAX_NOTES = 500
MAX_NOTES_PER_WINDOW = 30
_QUESTION_CHARS = 500
_ANSWER_CHARS = 300
#: Notes sent with one question: the latest ones, the best matches, and a few of the app's
#: other windows.
_RECENT, _MATCHING, _FROM_APP = 2, 3, 2
#: Applications whose windows are never remembered (matched inside the lower-cased name).
PRIVATE_APPS: tuple[str, ...] = (
    "seahorse", "keepass", "bitwarden", "1password", "secrets", "keyring", "passwords", "authenticator",
    "polkit", "gnome-control-center",
    # names and ids on macOS and Windows
    "onepassword", "lastpass", "dashlane", "enpass", "protonpass", "proton pass", "nordpass", "keychain",
    "systempreferences", "systemsettings",
)
#: Unsaved and unread markers that come and go in a title: "• a.py", "* a.py", "(3) Inbox".
_TITLE_MARKER = re.compile(r"^(?:[•●*✳]\s*|\(\d+\)\s*)+")
_WORD = re.compile(r"\w{3,}")


@dataclass(frozen=True)
class Note:
    app: str
    title: str
    question: str
    answer: str
    #: wall-clock seconds
    at: float
    #: hash of the window's text at that time ("" when the window had none)
    content: str = ""


@dataclass(frozen=True)
class Recall:
    """Notes for one question, oldest first."""

    window: tuple[Note, ...] = ()
    #: from other windows of the same application
    app: tuple[Note, ...] = ()

    def __len__(self) -> int:
        return len(self.window) + len(self.app)


class MemoryStore:
    """Keeps the notes in a JSON file that only the user can read."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> list[Note]:
        try:
            return [Note(**item) for item in json.loads(self._path.read_text(encoding="utf-8"))]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, TypeError) as exc:
            log.warning("ignoring unreadable memory file %s: %s", self._path, exc)
            return []

    def save(self, notes: Iterable[Note]) -> None:
        """Replace the file atomically; with no notes it is deleted. Never raises."""
        try:
            data = [asdict(note) for note in notes]
            if not data:
                self._path.unlink(missing_ok=True)
                return
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temp = self._path.with_suffix(".tmp")
            temp.unlink(missing_ok=True)
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False)
            os.replace(temp, self._path)
        except OSError as exc:
            log.warning("could not save the memory file: %s", exc)


class WindowMemory:
    def __init__(
        self,
        store: MemoryStore | None = None,
        days: int = 30,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._max_age = days * 86400
        self._clock = clock
        self._notes: list[Note] = store.load() if store is not None else []
        #: Paused: nothing is added or recalled; existing notes stay.
        self.paused = False

    def now(self) -> float:
        return self._clock()

    def add(self, app: str, title: str, question: str, answer: str, content: str = "") -> Note | None:
        """File one exchange. None when the window is unknown, private, or memory is paused."""
        if self.paused or not app or is_private(app):
            return None
        note = Note(app, _clean_title(title), _shorten(question, _QUESTION_CHARS),
                    _shorten(answer, _ANSWER_CHARS), self._clock(), content)
        same_window = [n for n in self._notes if _same_window(n, note.app, note.title)]
        if len(same_window) >= MAX_NOTES_PER_WINDOW:
            self._notes.remove(same_window[0])
        self._notes.append(note)
        self._prune()
        self._save()
        return note

    def recall(self, app: str, title: str, question: str, exclude: Iterable[Note | None] = ()) -> Recall:
        """Notes worth sending with ``question``. ``exclude``: already in the chat's history."""
        if self.paused or not app or is_private(app):
            return Recall()
        self._prune()
        title = _clean_title(title)
        skip = {id(note) for note in exclude}
        notes = [n for n in self._notes if n.app == app and id(n) not in skip]
        here = [n for n in notes if n.title == title]
        elsewhere = [n for n in notes if n.title != title]

        words = _words(question)
        recent = here[-_RECENT:]
        older = _best_matches(here[:-_RECENT], words, _MATCHING)
        return Recall(window=tuple(older + recent),
                      app=tuple(_best_matches(elsewhere, words, _FROM_APP)))

    def forget_window(self, app: str, title: str) -> int:
        """Delete the notes of one window; returns how many."""
        title = _clean_title(title)
        return self._keep([n for n in self._notes if not _same_window(n, app, title)])

    def forget_all(self) -> int:
        return self._keep([])

    def _keep(self, notes: list[Note]) -> int:
        removed = len(self._notes) - len(notes)
        self._notes = notes
        self._save()
        return removed

    def _prune(self) -> None:
        oldest = self._clock() - self._max_age
        self._notes = [n for n in self._notes if n.at >= oldest][-MAX_NOTES:]

    def _save(self) -> None:
        if self._store is not None:
            self._store.save(self._notes)


def is_private(app: str) -> bool:
    name = app.lower()
    return any(term in name for term in PRIVATE_APPS)


def content_hash(window_text: str) -> str:
    """Identify what a window showed without keeping it."""
    return hashlib.sha256(window_text.encode("utf-8")).hexdigest()[:16] if window_text else ""


def _same_window(note: Note, app: str, clean_title: str) -> bool:
    return note.app == app and note.title == clean_title


def _clean_title(title: str) -> str:
    return _TITLE_MARKER.sub("", " ".join(title.split()))


def _shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def _best_matches(notes: list[Note], words: set[str], count: int) -> list[Note]:
    """The ``count`` notes sharing most words with the question (newer first on a tie), in time order."""
    def overlap(note: Note) -> int:
        return len(words & _words(f"{note.question} {note.answer} {note.title}"))

    ranked = sorted(enumerate(notes), key=lambda item: (overlap(item[1]), item[0]), reverse=True)
    return [note for _, note in sorted(ranked[:count], key=lambda item: item[0])]

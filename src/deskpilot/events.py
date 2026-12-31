"""Event bus and the message types exchanged between the core and the UI.

The core never imports Qt. It publishes ``AgentEvent`` objects on the bus and
receives ``UserIntent`` objects from whatever front end is attached (Qt popup,
CLI, tests).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Literal, Union

from deskpilot.core.schemas import Step
from deskpilot.core.system_status import Finding, SystemStatus
from deskpilot.core.web_search import Source

log = logging.getLogger(__name__)


class AgentState(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    ANSWERING = "answering"
    PROPOSING = "proposing"
    AWAITING_APPROVAL = "awaiting_approval"
    ACTING = "acting"
    VERIFYING = "verifying"


class Decision(str, Enum):
    """Safety policy verdict for one action."""

    AUTO = "auto"
    CONFIRM = "confirm"
    DENY = "deny"


Mode = Literal["ask", "agent"]


@dataclass(frozen=True)
class AgentTarget:
    """The outside agent the user chose to answer, instead of the local models."""

    kind: Literal["claude", "opencode"]
    model: str
    #: folder whose files it may read ("": none)
    folder: str = ""
    allow_edits: bool = False

    @property
    def label(self) -> str:
        name = {"claude": "Claude Code", "opencode": "OpenCode"}[self.kind]
        return f"{name} · {self.model.rsplit('/', 1)[-1]}"


# ---------------------------------------------------------------- core → UI

@dataclass(frozen=True)
class StateChanged:
    state: AgentState


@dataclass(frozen=True)
class TranscriptReady:
    """Intent text understood from the user's voice (shown so the user can check it)."""

    text: str


@dataclass(frozen=True)
class AnswerChunk:
    text: str


@dataclass(frozen=True)
class AnswerDone:
    text: str


@dataclass(frozen=True)
class ActionProposed:
    step: Step
    decision: Decision
    reason: str
    # Target in screen (stream logical) coordinates, for drawing the click point.
    screen_xy: tuple[int, int] | None = None
    # PNG crop of the sent frame around the target with a marker (None if no point).
    preview_png: bytes | None = field(default=None, repr=False)
    # The UI-list element a press/set_text step acts on, e.g. 'button "7" in gnome-calculator'.
    target: str | None = None


@dataclass(frozen=True)
class ActionExecuted:
    step: Step
    ok: bool
    detail: str = ""


@dataclass(frozen=True)
class TaskFinished:
    reason: Literal["done", "ask_user", "rejected", "stopped", "limit", "error"]
    summary: str


@dataclass(frozen=True)
class ErrorEvent:
    kind: Literal["ollama_down", "model_missing", "portal_denied", "mic_unavailable", "model_output", "other"]
    message: str


@dataclass(frozen=True)
class ScreenRef:
    """A screen of this chat, for showing it. The title is screen data: untrusted."""

    number: int
    title: str = ""
    #: a small picture of it
    png: bytes = field(default=b"", repr=False, compare=False)


@dataclass(frozen=True)
class ScreenContext:
    """The screens the answer being prepared can use."""

    current: ScreenRef
    earlier: tuple[ScreenRef, ...] = ()
    #: how many notes from earlier chats are sent with this question
    notes: int = 0


@dataclass(frozen=True)
class NotesForgotten:
    count: int


@dataclass(frozen=True)
class ShareProposed:
    """The question and the following are about to go to an outside agent; the user decides."""

    target: str
    #: window whose text is sent, and how much of it
    window: str = ""
    characters: int = 0
    #: earlier questions and answers of this chat
    earlier: int = 0
    #: folder it may read, and also change with ``edits``
    folder: str = ""
    edits: bool = False
    #: whether a screenshot can go along, and whether that is suggested
    can_attach_screen: bool = False
    attach_screen: bool = False


@dataclass(frozen=True)
class AgentStatus:
    """What the outside agent is doing, such as reading a file."""

    text: str


@dataclass(frozen=True)
class SuhailFeels:
    """How Suhail feels about what he is about to say; ``feeling`` is a ``suhail.Feeling`` value."""

    feeling: str


@dataclass(frozen=True)
class SystemReading:
    """A new state of the computer, while the gauges are shown."""

    status: SystemStatus


@dataclass(frozen=True)
class ComputerAlert:
    """The computer needs attention soon, noticed without being asked."""

    finding: Finding


@dataclass(frozen=True)
class DocumentInfo:
    id: str
    name: str
    #: 0 for files without pages
    pages: int = 0
    #: scanned pages that still have to be read
    scans_left: int = 0
    #: downloaded from the web
    web: bool = False


@dataclass(frozen=True)
class LibraryChanged:
    """The documents that can be asked about now, oldest first."""

    documents: tuple[DocumentInfo, ...]


@dataclass(frozen=True)
class AnswerSources:
    """Where the answer just given comes from: (letter in the answer, document, page or None)."""

    sources: tuple[tuple[str, str, int | None], ...]
    #: of those that came from the web: (letter, address of the page, day it was fetched)
    links: tuple[tuple[str, str, str], ...] = ()


@dataclass(frozen=True)
class WebSetupNeeded:
    """The user wants to search the web, which was not set up yet."""

    request: str


@dataclass(frozen=True)
class WebStep:
    """What web search is doing. ``what``: the phrase, the engines that refused, or the site."""

    kind: Literal["setup", "ready", "phrase", "refused", "fetch"]
    what: str = ""


@dataclass(frozen=True)
class SourcesFound:
    """Offered to the user, who ticks what to add. Their texts come from the web: untrusted."""

    request: str
    sources: tuple[Source, ...]


@dataclass(frozen=True)
class SourcesAdded:
    request: str
    added: int
    failed: int


@dataclass(frozen=True)
class ChatCleared:
    """A new chat started: nothing before this event belongs to it."""


@dataclass(frozen=True)
class WorkProgress:
    """A long piece of work, such as hearing a lecture. ``what`` is "hearing", "reading" or "noting"."""

    what: str
    done: int
    total: int


@dataclass(frozen=True)
class LectureReady:
    """The lecture was summed up and can be taught or asked about."""

    name: str


@dataclass(frozen=True)
class ToolFinished:
    """A text tool is done; ``result`` is what the user may want to copy."""

    tool: str
    result: str = field(repr=False)


@dataclass(frozen=True)
class ScamChecked:
    level: Literal["none", "careful", "scam"]


@dataclass(frozen=True)
class ProjectOpened:
    """A folder of code can be asked about."""

    folder: str
    name: str
    files: int
    #: (language, number of files), most used first
    languages: tuple[tuple[str, int], ...] = ()
    #: files to start reading from
    start: tuple[str, ...] = ()
    #: there are more files than are looked at
    more: bool = False


@dataclass(frozen=True)
class ProjectStep:
    """The local model looked into the project."""

    kind: Literal["search", "read", "list"]
    what: str
    #: matches, lines or files
    count: int
    #: first line that was read
    start: int = 0


@dataclass(frozen=True)
class ProjectSources:
    """Places named in the answer, like "src/app.py:42": those that were read, and those that were not."""

    checked: tuple[str, ...]
    unchecked: tuple[str, ...] = ()


@dataclass(frozen=True)
class PhoneActivity:
    """A linked phone is being answered, or no longer. What it asks and gets is not told here."""

    active: bool


AgentEvent = Union[
    PhoneActivity,
    WorkProgress, LectureReady, ToolFinished, ScamChecked,
    StateChanged, ScreenContext, ChatCleared, NotesForgotten,
    ShareProposed, AgentStatus, SuhailFeels, SystemReading, ComputerAlert,
    LibraryChanged, AnswerSources, ProjectOpened, ProjectStep, ProjectSources, TranscriptReady, AnswerChunk, AnswerDone,
    WebSetupNeeded, WebStep, SourcesFound, SourcesAdded,
    ActionProposed, ActionExecuted, TaskFinished, ErrorEvent,
]


# ---------------------------------------------------------------- UI → core

@dataclass(frozen=True)
class TextIntent:
    text: str
    mode: Mode = "ask"
    #: who answers in ask mode (None: the local models)
    agent: AgentTarget | None = None
    #: talk with Suhail, the character on the window, instead of asking about the screen
    to_suhail: bool = False
    #: ask about this computer's hardware instead of the screen
    about_computer: bool = False
    #: ask about the documents the user added
    about_documents: bool = False
    #: ask about the code in this folder ("": none)
    project: str = ""


@dataclass(frozen=True)
class AudioIntent:
    wav: bytes = field(repr=False)
    mode: Mode = "ask"
    agent: AgentTarget | None = None
    #: talk with Suhail, the character on the window, instead of asking about the screen
    to_suhail: bool = False
    #: ask about this computer's hardware instead of the screen
    about_computer: bool = False
    #: ask about the documents the user added
    about_documents: bool = False
    #: the user talks to the teacher
    in_lesson: bool = False
    #: ask about the code in this folder ("": none)
    project: str = ""


@dataclass(frozen=True)
class ToolIntent:
    """Work on a text the user copied. The screen is not looked at."""

    #: "translate", "scam" or "text", which follows ``task``
    kind: str
    text: str = field(repr=False)
    task: str = ""
    #: a model that is better at this; the usual one is used if it is not installed
    model: str = ""


@dataclass(frozen=True)
class LectureIntent:
    """Sum up a document or a recording."""

    path: str


@dataclass(frozen=True)
class LessonIntent:
    """What the user says in a lesson. ``start`` begins a new one, about the screen or the last lecture."""

    text: str
    start: Literal["", "screen", "lecture"] = ""


@dataclass(frozen=True)
class ApprovalIntent:
    approved: bool
    #: for ShareProposed: send the screenshot too
    attach_screen: bool = False


@dataclass(frozen=True)
class StopIntent:
    """Kill switch."""


@dataclass(frozen=True)
class NewChatIntent:
    """Forget the conversation and its saved screens."""


@dataclass(frozen=True)
class ForgetIntent:
    """Delete notes from earlier chats: of the window last asked about, or all of them."""

    scope: Literal["window", "all"]


@dataclass(frozen=True)
class AddDocumentsIntent:
    paths: tuple[str, ...]


@dataclass(frozen=True)
class SetUpWebIntent:
    """Download the search service, then search for ``request`` if there is one."""

    request: str = ""


@dataclass(frozen=True)
class SearchWebIntent:
    request: str


@dataclass(frozen=True)
class AddSourcesIntent:
    """Add these of the sources offered last, counted from 0, to the documents."""

    numbers: tuple[int, ...]


@dataclass(frozen=True)
class UpdateWebIntent:
    """Fetch a newer version of the search service."""


@dataclass(frozen=True)
class OpenProjectIntent:
    """Look at a folder of code, to ask about it."""

    folder: str


@dataclass(frozen=True)
class RemoveDocumentIntent:
    """Take a document out of the library. The file itself is not touched."""

    id: str


@dataclass(frozen=True)
class WatchComputerIntent:
    """Start or stop publishing ``SystemReading`` every few seconds."""

    on: bool


@dataclass(frozen=True)
class PauseMemoryIntent:
    """While paused, nothing is remembered and no note is used."""

    paused: bool


@dataclass(frozen=True)
class PrepareIntent:
    """The user started typing or talking: get what the question will need ready."""

    voice: bool = False
    #: False for agent mode, which looks at the screen itself at every step
    screen: bool = True


UserIntent = Union[ToolIntent, LectureIntent, LessonIntent, TextIntent, AudioIntent, ApprovalIntent, StopIntent, NewChatIntent,
                   ForgetIntent, PauseMemoryIntent, PrepareIntent, WatchComputerIntent,
                   AddDocumentsIntent, OpenProjectIntent, RemoveDocumentIntent,
                   SetUpWebIntent, SearchWebIntent, AddSourcesIntent, UpdateWebIntent]


# ---------------------------------------------------------------- bus

Listener = Callable[[AgentEvent], None]


class EventBus:
    """Synchronous fan-out of ``AgentEvent`` to listeners.

    Listeners must be fast and non-blocking (the Qt popup only queues UI updates).
    A failing listener is logged and never breaks the publisher.
    """

    def __init__(self) -> None:
        self._listeners: list[Listener] = []

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def publish(self, event: AgentEvent) -> None:
        for listener in list(self._listeners):
            try:
                listener(event)
            except Exception:  # noqa: BLE001 - a UI bug must not kill the agent
                log.exception("event listener failed for %r", type(event).__name__)

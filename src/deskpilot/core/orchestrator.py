"""Agent orchestrator: the state machine plus the Observe -> Plan -> Act -> Verify loop.

HLD §4.7 (state machine and loop), §4.8 (policy gate), §5 (data flow), §8 (errors).

The orchestrator is driven by ``UserIntent`` objects (``handle``) and reports
everything through the ``EventBus``. It never imports Qt and never touches the
real platform: capture and input arrive through the ``ScreenSource`` /
``InputSink`` interfaces, the model through ``ModelClient``.

Audit records are plain text/JSON; images and audio never go into them.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from deskpilot.core.coords import (
    frame_to_png_b64,
    frames_differ,
    image_hash,
    image_to_logical,
    point_preview,
    prepare_frame,
    thumbnail_png,
)
from deskpilot.core.documents import (
    SCAN_PROMPT,
    WORDS_SCHEMA,
    Document,
    DocumentError,
    Library,
    Passage,
    asks_about_documents,
    build_document_messages,
    build_word_messages,
    cited,
    read_words,
)
from deskpilot.core.formulas import readable
from deskpilot.core.grammar import Gender, speak
from deskpilot.core.phone import HISTORY_KEPT, PhoneEvent, PhoneProblem, PhoneQuestion, build_phone_messages, open_photo
from deskpilot.core.policy import SafetyPolicy, Verdict
from deskpilot.core.ports import (
    AgentActivity,
    AgentError,
    AgentRequest,
    AgentRunner,
    AuditSink,
    SearchError,
    InvalidModelOutput,
    Message,
    ModelClient,
    ModelError,
    ModelMissing,
    OllamaUnavailable,
)
from deskpilot.core.project import Project, ProjectError
from deskpilot.core.project_agent import Look, answer_about, show_places
from deskpilot.core.prompts import (
    TRANSCRIBE_PROMPT,
    StepRecord,
    build_agent_messages,
    build_agent_prompt,
    build_ask_messages,
    build_session_messages,
    format_memory,
)
from deskpilot.core.screen_session import Exchange, ScreenSession, ScreenView
from deskpilot.core import scam, study, text_tools
from deskpilot.core.speech import is_prompt_echo, screen_names, trim_to_speech
from deskpilot.core.study_files import AUDIO_FILES
from deskpilot.core.suhail import (
    DiaryStore,
    Feeling,
    FeelingReader,
    build_messages,
    care_for,
    chapter_for,
    is_called,
    name_for,
)
from deskpilot.core.system_status import SystemMonitor, asks_about_computer, build_system_messages
from deskpilot.core.web_search import asks_for_web
from deskpilot.core.web_sources import WebSources
from deskpilot.core.window_memory import Recall, WindowMemory, content_hash, is_private
from deskpilot.core.window_text import format_window_text
from deskpilot.core.schemas import ELEMENT_ACTIONS, POINTER_ACTIONS, TERMINAL_ACTIONS, Action, Step
from deskpilot.events import (
    AddDocumentsIntent,
    AddSourcesIntent,
    SearchWebIntent,
    SetUpWebIntent,
    UpdateWebIntent,
    AnswerSources,
    DocumentInfo,
    LectureIntent,
    LectureReady,
    LessonIntent,
    LibraryChanged,
    OpenProjectIntent,
    PhoneActivity,
    ProjectOpened,
    ProjectSources,
    ProjectStep,
    RemoveDocumentIntent,
    ScamChecked,
    ToolFinished,
    ToolIntent,
    WorkProgress,
    ActionExecuted,
    ActionProposed,
    AgentState,
    AgentStatus,
    AgentTarget,
    AnswerChunk,
    AnswerDone,
    ApprovalIntent,
    AudioIntent,
    ChatCleared,
    Decision,
    ErrorEvent,
    EventBus,
    ForgetIntent,
    NewChatIntent,
    NotesForgotten,
    PauseMemoryIntent,
    PrepareIntent,
    ScreenContext,
    ScreenRef,
    ShareProposed,
    StateChanged,
    StopIntent,
    SuhailFeels,
    SystemReading,
    TaskFinished,
    TextIntent,
    TranscriptReady,
    UserIntent,
    WatchComputerIntent,
)
from deskpilot.platform.base import (
    OWN_WINDOW_APPS,
    Frame,
    InputSink,
    PermissionDenied,
    PlatformError,
    Rect,
    ScreenSource,
    UiElement,
    UiSnapshot,
    UiTree,
    WindowInfo,
    WindowSource,
    WindowText,
)

log = logging.getLogger(__name__)

#: Actions whose effect should be visible on screen; no change means they probably did nothing.
_SCREEN_CHANGING_ACTIONS: frozenset[str] = frozenset(
    {"click", "double_click", "right_click", "type", "key", "open_app"}
)

_MSG_BUSY = "busy: a task is already running; stop it first / ما زلت أعمل على طلب سابق، ⟨أوقفيه|أوقفه⟩ أولاً"
_MSG_NO_SPEECH = "no speech heard / لم أسمع كلاماً"
_MSG_NOT_LOOKING = ("Looking at the screen is turned off. The eye at the top turns it on / "
                    "رؤية الشاشة متوقفة، ويمكن تشغيلها بزر العين في الأعلى")
_MSG_NEED_PERMISSION = "Agent mode needs screen capture and input permission / التحكم بالجهاز يحتاج إذن رؤية الشاشة والتحكم بها"
_MSG_BAD_AUDIO = "could not understand the audio / لم أفهم التسجيل"
_MSG_BAD_STEP = "The model did not return a valid step / لم يقترح الموديل خطوة صالحة"

Sleep = Callable[[float], Awaitable[None]]


@dataclass
class LoopLimits:
    max_steps: int = 25
    max_seconds: float = 300
    max_failures: int = 3
    history_steps: int = 6
    verify_retries: int = 2
    settle_ms: int = 500
    #: after open_app, keep looking this long for the new window before calling it unchanged
    app_start_ms: int = 4000
    max_side: int = 1280
    wait_seconds: float = 1.0


#: A screen captured ahead of the question is used if it still matches at the time of asking and
#: is not older than this; without window text only the image can tell, so it ages faster.
_PREPARED_SECONDS = 30.0
_PREPARED_IMAGE_ONLY_SECONDS = 10.0
#: Seconds between readings for the gauges, and how many questions about the computer are remembered.
_READING_SECONDS = 2.0
_CHECKUPS_KEPT = 4
_READINGS_KEPT = 3  # questions about documents
_EMBED_BATCH = 16
#: More new passages than this are embedded on the GPU (0.02 s each instead of 0.25 s).
_MANY_PASSAGES = 40
#: So many missing vectors are made up for while the user waits for an answer; with more, words must do.
_FEW_PASSAGES = 8
#: Suhail: seconds per word when he tells a chapter, exchanges he remembers, how freely he speaks.
_TELLING_PAUSE = 0.07
_TALES_KEPT = 6
_TALE_TEMPERATURE = 0.7
#: Stands in for the question while the model reads the screen ahead of it. The length is measured,
#: not decoration: qwen3.5 can only resume at a point the server saves 512 tokens before the end of
#: a prompt. That point has to fall after the screenshot and before the question; 490-500 filler
#: tokens put it there for every screen (first token 0.12 s instead of 1.6 s), 480 and 505 do not.
_PLACEHOLDER_QUESTION = "?" + " a" * 495


@dataclass(frozen=True)
class _Capture:
    """The screen at one moment, with what its front window says."""

    frame: Frame
    window: WindowText | None
    text: str
    at: float

    @property
    def app(self) -> str:
        return self.window.app if self.window is not None else ""

    @property
    def title(self) -> str:
        return self.window.title if self.window is not None else ""

    def still_shows(self, now: _Capture) -> bool:
        limit = _PREPARED_SECONDS if self.text else _PREPARED_IMAGE_ONLY_SECONDS
        return (now.at - self.at <= limit
                and (self.app, self.title, self.text) == (now.app, now.title, now.text)
                and not frames_differ(self.frame, now.frame))


def _screen_ref(screen: ScreenView) -> ScreenRef:
    return ScreenRef(screen.number, screen.title or screen.app, thumbnail_png(screen.frame))


def _exchange_key(exchange: Exchange) -> str:
    return f"turn:{content_hash(exchange.question + chr(0) + exchange.answer)}"


@dataclass
class _AgentRun:
    """Mutable state of one agent task."""

    goal: str
    started: float
    steps: list[StepRecord] = field(default_factory=list)
    failures: int = 0
    unchanged: int = 0
    last_action: Action | None = None
    frame: Frame | None = None
    #: elements of the window the model sees this step (None: no accessibility tree)
    ui: UiSnapshot | None = None
    #: app of the last open_app, used to find its window when nothing usable has focus
    app_hint: str | None = None
    #: element of the step being run, for the step history (ids do not last between steps)
    target: str | None = None


def _prefer_element_action(step: Step, ui: UiSnapshot | None) -> Step:
    """A small model sometimes names an element on click/type instead of press/set_text.

    With an element id and no box the intent is clear: click becomes press. type inserts
    while set_text replaces, so type becomes set_text only for an empty single-line field,
    where both mean the same.
    """
    action = step.action
    if action.element is None or action.x is not None or action.y is not None:
        return step
    kind = None
    if action.type == "click":
        kind = "press"
    elif action.type == "type":
        element = ui.get(action.element) if ui is not None else None
        if element is not None and element.editable and not element.text and not element.multi_line:
            kind = "set_text"
    if kind is None:
        return step
    return step.model_copy(update={"action": action.model_copy(update={"type": kind})}, deep=True)


def _describe_target(step: Step, element: UiElement | None) -> str | None:
    """'button "7" in gnome-calculator'; for set_text, also what it would replace."""
    if element is None:
        return None
    target = f"{element.describe()} in {element.app}"
    if step.action.type == "set_text":
        if element.multi_line:
            target += " (replaces all its text)"
        elif element.text:
            old = element.text if len(element.text) <= 30 else element.text[:29] + "…"
            target += f' (replaces "{old}")'
    return target


def error_event_for(exc: Exception) -> ErrorEvent:
    """Map a failure to the event the UI shows (HLD §8)."""
    message = str(exc) or type(exc).__name__
    if isinstance(exc, OllamaUnavailable):
        return ErrorEvent("ollama_down", message)
    if isinstance(exc, ModelMissing):
        return ErrorEvent("model_missing", message)
    if isinstance(exc, InvalidModelOutput):
        return ErrorEvent("model_output", message)
    if isinstance(exc, PermissionDenied):
        return ErrorEvent("portal_denied", message)
    return ErrorEvent("other", message)


_WEB_INTENTS = (SetUpWebIntent, SearchWebIntent, AddSourcesIntent, UpdateWebIntent)
_WebIntent = SetUpWebIntent | SearchWebIntent | AddSourcesIntent | UpdateWebIntent
_TaskIntent = TextIntent | AudioIntent | ToolIntent | LectureIntent | LessonIntent | _WebIntent


class Orchestrator:
    def __init__(
        self,
        bus: EventBus,
        model: ModelClient,
        policy: SafetyPolicy,
        audit: AuditSink,
        screen: ScreenSource | None = None,
        input_sink: InputSink | None = None,
        limits: LoopLimits | None = None,
        exclusion: Callable[[], list[Rect]] = lambda: [],
        clock: Callable[[], float] = time.monotonic,
        sleep: Sleep = asyncio.sleep,
        before_act: Callable[[], Awaitable[None]] | None = None,
        after_act: Callable[[], Awaitable[None]] | None = None,
        ensure_platform: Callable[[], Awaitable[None]] | None = None,
        windows: WindowSource | None = None,
        ui_tree: UiTree | None = None,
        memory: WindowMemory | None = None,
        agents: AgentRunner | None = None,
        diary: DiaryStore | None = None,
        system: SystemMonitor | None = None,
        library: Library | None = None,
        read_document: Callable[[Path], Document] | None = None,
        picture_of_page: Callable[[Path, int], bytes] | None = None,
        read_audio: Callable[[Path], Awaitable[list[bytes]]] | None = None,
        web: WebSources | None = None,
    ) -> None:
        self._bus = bus
        self._model = model
        self._policy = policy
        self._audit_sink = audit
        self._screen = screen
        self._input = input_sink
        self._windows = windows
        self._ui_tree = ui_tree
        self._limits = limits if limits is not None else LoopLimits()
        self._exclusion = exclusion
        self._clock = clock
        self._sleep = sleep
        # UI hooks around each action: hide our popup so it neither keeps keyboard focus
        # nor receives the click, then bring it back (HLD §4.1).
        self._before_act = before_act
        self._after_act = after_act
        # Lazily (re-)request the portal permission for agent mode (HLD §8).
        self._ensure_platform = ensure_platform

        self._may_look = True  # the user's own switch, whatever the system allows
        self._task_looks = False  # the running task controls the desktop or shares with an outside agent

        self._state = AgentState.IDLE
        self._task: asyncio.Task[None] | None = None
        # Work started before the question is asked (see _prepare).
        self._prepared: _Capture | None = None
        self._head_start: asyncio.Task[None] | None = None
        self._approval: asyncio.Future[bool] | None = None
        self._session = ScreenSession()
        self._memory = memory
        self._agents = agents
        self._diary = diary or DiaryStore()
        self._system = system
        self._library = library or Library()
        self._read_document = read_document
        self._readings: list[tuple[str, str]] = []  # questions about the documents
        self._adding: set[asyncio.Task[None]] = set()
        self._project: Project | None = None  # the folder of code last asked about
        self._project_talk: list[tuple[str, str]] = []
        self._picture_of_page = picture_of_page
        self._read_audio = read_audio
        self._web = web
        self._lecture: study.Lecture | None = None  # the last one that was summed up
        self._lesson: study.Lesson | None = None
        # How the user is addressed, who speaks, and what the model is told about both.
        self.address: Gender = "f"
        self.companion: Gender = "f"
        self.language = "ar"
        self.persona = ""
        self._studying: asyncio.Task[None] | None = None  # vectors and scanned pages, in the background
        self._reading_page: asyncio.Task[str] | None = None
        self._by_meaning = True  # False once the embedding model turned out to be missing
        self._watching: asyncio.Task[None] | None = None
        self._checkups: list[tuple[str, str]] = []  # questions about the computer, apart from the screen
        self._tales: list[tuple[str, str]] = []  # the talk with Suhail, apart from the work
        # What the user already agreed to send in this chat: (agent kind, item) -> with screenshot.
        self._shared: dict[tuple[str, str], bool] = {}
        self._attach_screen = False
        # (app, title) of the window last asked about, for "forget this window"
        self._last_window = ("", "")
        # The app that was in front before the popup took focus (see set_window_hint).
        self._window_hint: str | None = None
        self._window_title_hint: str | None = None
        # True while no task is in flight; _finish() fires only once per task.
        self._finished = True

    # ------------------------------------------------------------ public API

    @property
    def state(self) -> AgentState:
        return self._state

    async def handle(self, intent: UserIntent) -> None:
        if isinstance(intent, StopIntent):
            await self.stop()
        elif isinstance(intent, NewChatIntent):
            await self.stop()
            self._session.clear()
            self._tales.clear()
            self._checkups.clear()
            self._readings.clear()
            self._project_talk.clear()
            self._lesson = self._lecture = None
            self._shared.clear()
            if self._web is not None:
                self._web.forget()
            self._publish(ChatCleared())
        elif isinstance(intent, AddDocumentsIntent):
            self._in_background(self._add_documents(intent.paths))
        elif isinstance(intent, OpenProjectIntent):
            self._in_background(self._show_project(intent.folder))
        elif isinstance(intent, RemoveDocumentIntent):
            self._library.remove(intent.id)
            self.publish_library()
        elif isinstance(intent, WatchComputerIntent):
            self._watch_computer(intent.on)
        elif isinstance(intent, PrepareIntent):
            self._start_preparing(intent)
        elif isinstance(intent, ForgetIntent):
            self._forget(intent.scope)
        elif isinstance(intent, PauseMemoryIntent):
            if self._memory is not None:
                self._memory.paused = intent.paused
        elif isinstance(intent, ApprovalIntent):
            self._attach_screen = intent.attach_screen
            self._resolve_approval(intent.approved)
        elif isinstance(intent, (TextIntent, AudioIntent, ToolIntent, LectureIntent, LessonIntent, *_WEB_INTENTS)):
            self._start_task(intent)
        else:
            log.warning("ignoring unknown intent %r", type(intent).__name__)

    async def stop(self) -> None:
        """Kill switch: reject a pending approval, cancel the running task, end IDLE."""
        self._resolve_approval(False)
        self._drop_head_start()
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if not self._finished:
            # The task was cancelled before it ever ran, so its handler never fired.
            self._finish("stopped", "Stopped")
        self._set_state(AgentState.IDLE)

    def set_window_hint(self, app: str | None, title: str | None = None) -> None:
        """Remember the app the user was in when they opened DeskPilot.

        While the popup has focus, the focused window is DeskPilot itself, which the UI tree
        skips; this hint lets the first agent step still list the elements of the user's window,
        and ask mode read its text. None: the window in front is unknown, so nothing is read
        rather than the text of a window the user already left.
        """
        self._window_hint = app or None
        self._window_title_hint = title or None

    def attach_platform(self, screen: ScreenSource | None, input_sink: InputSink | None) -> None:
        """Attach capture/input once the portal permission is granted (they start as None).

        Nothing is attached while the user has turned looking at the screen off.
        """
        self._screen = screen if self._may_look else None
        self._input = input_sink if self._may_look else None

    async def allow_looking(self, on: bool) -> None:
        """The user's switch. Off detaches the screen at once and ends the work that depends on it."""
        self._may_look = on
        if on:
            return
        self.attach_platform(None, None)
        self._drop_head_start()
        if self._task_looks and self._task is not None and not self._task.done():
            await self.stop()

    async def wait_idle(self) -> None:
        task = self._task
        if task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def preload(self) -> None:
        try:
            await self._model.preload()
        except ModelError as exc:
            self._publish(error_event_for(exc))
        except Exception as exc:  # noqa: BLE001 - preload is best effort and must not raise
            log.exception("model preload failed")
            self._publish(ErrorEvent("other", str(exc) or type(exc).__name__))

    # --------------------------------------------------------- intent helpers

    def _start_task(self, intent: _TaskIntent) -> None:
        if self._task is not None and not self._task.done():
            self._publish(ErrorEvent("other", _MSG_BUSY))
            return
        self._finished = False
        self._interrupt_reading()
        self._task_looks = isinstance(intent, (TextIntent, AudioIntent)) and (
            intent.mode == "agent" or intent.agent is not None)
        self._task = asyncio.create_task(self._run(intent))

    def _interrupt_reading(self) -> None:
        if self._reading_page is not None:
            self._reading_page.cancel()  # the user comes first; the page is read again afterwards

    def _resolve_approval(self, approved: bool) -> None:
        future = self._approval
        if future is not None and not future.done():
            future.set_result(approved)

    # ------------------------------------------------------------- task shell

    async def _run(self, intent: _TaskIntent) -> None:
        try:
            if isinstance(intent, _WEB_INTENTS):
                await self._run_web(intent)
                return
            if isinstance(intent, ToolIntent):
                await self._run_tool(intent)
                return
            if isinstance(intent, LectureIntent):
                await self._run_lecture(Path(intent.path))
                return
            if isinstance(intent, LessonIntent):
                await self._run_lesson(intent)
                return
            if intent.mode == "agent":
                text = await self._resolve_text(intent, "")
                if text is not None:
                    await self._run_agent(text)
                return
            if isinstance(intent, AudioIntent) and intent.in_lesson:
                text = await self._resolve_text(intent, "")
                if text is not None:
                    await self._run_lesson(LessonIntent(text))
                return
            if intent.to_suhail:  # nothing on the screen concerns him
                text = await self._resolve_text(intent, "")
                if text is not None:
                    await self._run_suhail(text)
                return
            if intent.project:
                text = await self._resolve_text(intent, "")
                if text is not None:
                    await self._run_project(text, intent.project)
                return
            if isinstance(intent, TextIntent) and intent.agent is None and (request := self._web_request(intent.text)):
                await self._run_web(SearchWebIntent(request))
                return
            if intent.about_documents:
                text = await self._resolve_text(intent, "")
                if text is not None and (request := self._web_request(text)):
                    await self._run_web(SearchWebIntent(request))
                elif text is not None:
                    await self._run_documents(text, spoken=isinstance(intent, AudioIntent))
                return
            if intent.about_computer:
                text = await self._resolve_text(intent, "")
                if text is not None and (request := self._web_request(text)):
                    await self._run_web(SearchWebIntent(request))
                elif text is not None:
                    await self._run_checkup(text, spoken=isinstance(intent, AudioIntent))
                return
            # The screen is checked while the speech is transcribed; names come from the capture
            # made when the user started talking.
            prepared = self._prepared
            looking = asyncio.create_task(self._capture_for_question())
            try:
                known = prepared if prepared is not None or isinstance(intent, TextIntent) else await looking
                text = await self._resolve_text(intent, known.text if known is not None else "")
                spoken = isinstance(intent, AudioIntent)
                if text is None:
                    return
                if intent.agent is None and (request := self._web_request(text)):
                    await self._run_web(SearchWebIntent(request))
                elif intent.agent is None and is_called(text):
                    await self._run_suhail(text)
                elif intent.agent is None and self._system is not None and asks_about_computer(text):
                    await self._run_checkup(text, spoken)
                elif intent.agent is None and self._library.documents and asks_about_documents(text):
                    await self._run_documents(text, spoken)
                elif intent.agent is not None:
                    await self._run_outside(text, await looking, intent.agent, spoken)
                else:
                    await self._run_ask(text, await looking, spoken=spoken)
            finally:
                looking.cancel()
        except asyncio.CancelledError:
            self._finish("stopped", "Stopped")
            raise
        except Exception as exc:  # noqa: BLE001 - every failure must end the task cleanly
            self._report_failure(exc)
        finally:
            self._finished = True
            self._set_state(AgentState.IDLE)

    def _report_failure(self, exc: Exception) -> None:
        if not isinstance(exc, (ModelError, PlatformError, AgentError, DocumentError, ProjectError, SearchError)):
            log.exception("unexpected error in task")
        self._publish(error_event_for(exc))
        self._finish("error", str(exc) or type(exc).__name__)

    async def _resolve_text(
        self, intent: TextIntent | AudioIntent, window_text: str
    ) -> str | None:
        """Return the user's request as text; ``None`` means the task already finished."""
        if isinstance(intent, TextIntent):
            return intent.text
        self._set_state(AgentState.THINKING)
        wav = trim_to_speech(intent.wav)
        if wav is None:
            self._publish(ErrorEvent("other", _MSG_NO_SPEECH))
            self._finish("error", _MSG_NO_SPEECH)
            return None
        names = screen_names(window_text)
        text = await self._transcribe(wav, names)
        if names and self._web_request(text):  # no name from the screen may get into a web search
            text = await self._transcribe(wav)
        if not text:
            self._publish(ErrorEvent("other", _MSG_BAD_AUDIO))
            self._finish("error", _MSG_BAD_AUDIO)
            return None
        self._publish(TranscriptReady(text))
        return text

    async def _transcribe(self, wav: bytes, names: Sequence[str] = ()) -> str:
        """The words of a recording; "" if they could not be understood."""
        text = (await self._model.transcribe(wav, names)).strip()
        if names and is_prompt_echo(text, TRANSCRIBE_PROMPT):  # the names can trigger it
            text = (await self._model.transcribe(wav)).strip()
        return "" if is_prompt_echo(text, TRANSCRIBE_PROMPT) else text

    # -------------------------------------------------------------- ask mode

    def _start_preparing(self, intent: PrepareIntent) -> None:
        """Get a head start while the user is still typing or talking. Never disturbs a task."""
        if self._task is not None and not self._task.done():
            return
        self._drop_head_start()
        self._head_start = asyncio.create_task(self._prepare(intent))

    def _drop_head_start(self) -> None:
        self._prepared = None
        if self._head_start is not None:
            self._head_start.cancel()  # also ends the request, so the GPU is free again
            self._head_start = None

    async def _prepare(self, intent: PrepareIntent) -> None:
        """Capture the screen and let the model read it before the question arrives."""
        capture = await self._capture() if intent.screen else None
        if capture is None and intent.voice:
            await self._quietly("preload_voice")
        if capture is None:
            return
        self._prepared = capture
        session = self._session.copy()
        screen = session.observe(capture.frame, capture.text, capture.app, capture.title, self._clock())
        recall = self._recall(_PLACEHOLDER_QUESTION, screen, session)
        await self._quietly(
            "prefill", self._ask_messages(_PLACEHOLDER_QUESTION, screen, recall, session), voice=intent.voice)

    async def _quietly(self, name: str, *args: Any, **kwargs: Any) -> None:
        """Call an optional model method; a failed head start only means no head start."""
        method = getattr(self._model, name, None)
        if method is None:
            return
        try:
            await method(*args, **kwargs)
        except ModelError as exc:
            log.debug("%s failed: %s", name, exc)

    async def _capture(self) -> _Capture | None:
        """The screen and its front window now; None if capture is unavailable."""
        frame = await self._try_grab_frame()
        if frame is None:
            return None
        if not self._may_look:  # turned off meanwhile
            return None
        window = await self._read_window()
        text = format_window_text(window) if window is not None else ""
        return _Capture(frame, window, text, self._clock())

    async def _capture_for_question(self) -> _Capture | None:
        """The prepared capture if the screen has not changed since, else a fresh one."""
        fresh = await self._capture()
        prepared = self._prepared
        if fresh is not None and prepared is not None and prepared.still_shows(fresh):
            self._prepared, self._head_start = None, None  # its request goes on; ours follows it
            return prepared
        self._drop_head_start()
        return fresh

    async def _run_ask(self, text: str, capture: _Capture | None, spoken: bool = False) -> None:
        self._set_state(AgentState.THINKING)
        if not self._may_look:  # turned off while the question was still being heard
            capture = None
        screen = None
        if capture is not None:
            screen = self._session.observe(
                capture.frame, capture.text, capture.app, capture.title, self._clock())
            self._last_window = (screen.app, screen.title)
        memory = self._recall(text, screen) if screen is not None else Recall()
        if screen is not None:
            self._publish(ScreenContext(
                _screen_ref(screen), tuple(map(_screen_ref, self._session.earlier)), notes=len(memory)))
        answer = await self._stream_answer(
            self._ask_messages(text, screen, memory, spoken=spoken), voice=spoken)
        self._publish(AnswerDone(answer))
        self._gain_feather()
        note = None
        private = self._session.holds_private
        if self._memory is not None and screen is not None and not private:
            note = self._memory.add(screen.app, screen.title, text, answer, content_hash(screen.text))
        self._session.remember(text, answer, screen, keep=self._limits.history_steps, note=note,
                               private=private)

    # ---------------------------------------------------- documents

    def _in_background(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(work)
        self._adding.add(task)
        task.add_done_callback(self._adding.discard)

    def publish_library(self) -> None:
        self._publish(LibraryChanged(tuple(
            DocumentInfo(d.id, d.name, len(d.pages) if d.has_pages else 0, len(d.scans), bool(d.url))
            for d in self._library.documents)))

    async def _add_documents(self, paths: Sequence[str]) -> None:
        """Read files in the background; each failure is told and does not stop the others."""
        if self._read_document is None:
            return
        for path in paths:
            try:
                self._library.add(await asyncio.to_thread(self._read_document, Path(path)))
            except DocumentError as exc:
                self._publish(ErrorEvent("other", str(exc)))
            except Exception:  # noqa: BLE001 - one file must not stop the others
                log.exception("reading %s failed", path)
                self._publish(ErrorEvent("other", f"{Path(path).name}: could not be read / تعذرت قراءته"))
        # Splitting the documents is slow, so it gets a thread. The database only works in this one.
        await asyncio.to_thread(lambda: self._library.index)
        self._library.tidy()
        self.publish_library()
        self.study_documents()

    def study_documents(self) -> None:
        """Prepare in the background what is not ready yet: vectors, and the text of scanned pages."""
        if self._studying is None or self._studying.done():
            self._studying = asyncio.create_task(self._study())

    async def stop_studying(self) -> None:
        if self._studying is not None:
            self._studying.cancel()
            await asyncio.gather(self._studying, return_exceptions=True)

    async def _study(self) -> None:
        try:
            many = False
            while True:
                if self._task is not None and not self._task.done():
                    await asyncio.wait({self._task})
                missing = self._library.without_vectors() if self._by_meaning else []
                if missing:
                    many = many or len(missing) > _MANY_PASSAGES
                    await self._embed_passages(missing[:_EMBED_BATCH], many)
                    continue
                if many and self._by_meaning:
                    many = False
                    await self._model.release_embedder()
                if self._picture_of_page is None or (scan := self._library.next_scan()) is None:
                    return
                await self._read_scan(*scan)
        except ModelError as exc:
            log.warning("the documents are not fully prepared: %s", exc)
        except Exception:
            log.exception("preparing the documents failed")

    async def _embed_passages(self, texts: Sequence[str], many: bool = False) -> None:
        try:
            self._library.add_vectors(texts, await self._model.embed(texts, many))
        except ModelMissing as exc:
            self._by_meaning = False
            log.warning("documents are searched by words only: %s", exc)

    async def _read_scan(self, document: Document, page: int) -> None:
        assert self._picture_of_page is not None
        try:
            picture = await asyncio.to_thread(self._picture_of_page, Path(document.path), page)
        except DocumentError as exc:
            log.warning("scanned pages stay unread: %s", exc)
            self._library.drop_scans(document)
            self.publish_library()
            return
        if self._task is not None and not self._task.done():
            return
        self._reading_page = asyncio.create_task(self._model.read_page(picture, SCAN_PROMPT))
        try:
            await asyncio.wait({self._reading_page})
            if self._reading_page.cancelled():
                return
            self._library.scan_read(document, page, self._reading_page.result())
        finally:
            self._reading_page.cancel()
            self._reading_page = None
        self.publish_library()

    async def _refresh_documents(self) -> None:
        """Read files again that were changed since; one that cannot be read keeps its old text."""
        for document in self._library.changed() if self._read_document is not None else ():
            with contextlib.suppress(DocumentError):
                self._library.add(await asyncio.to_thread(self._read_document, Path(document.path)))
                self.publish_library()

    # ---------------------------------------------------- sources from the web

    def _web_request(self, text: str) -> str:
        return asks_for_web(text) if self._web is not None else ""

    async def _run_web(self, intent: _WebIntent) -> None:
        if self._web is None:
            return
        self._set_state(AgentState.THINKING)
        if isinstance(intent, UpdateWebIntent):
            await self._web.update(self._publish)
        elif isinstance(intent, AddSourcesIntent):
            if self._read_document is None:
                return
            try:
                await self._web.add(intent.numbers, self._read_document, self._library, self._publish, self._write)
                await asyncio.to_thread(lambda: self._library.index)  # slow, like in _add_documents
                self._library.tidy()
            finally:  # also after Stop, for what was added until then
                self.publish_library()
                self.study_documents()
        else:
            if isinstance(intent, SetUpWebIntent):
                await self._web.set_up(self._publish)
            if intent.request:
                await self._web.search(intent.request, self._model, self._publish, self._write)

    async def _run_documents(self, text: str, spoken: bool) -> None:
        """Answer from the user's documents, with sources. The screen is not used."""
        self._set_state(AgentState.THINKING)
        readings = self._readings[-_READINGS_KEPT:]
        passages = await self._find_passages(text, spoken, readings)
        messages = self._dress(build_document_messages(text, passages, readings))
        answer = await self._stream_answer(messages, voice=spoken)
        self._publish(AnswerDone(answer))
        if sources := cited(answer, passages):
            pages = {d.id: d for d in self._library.documents if d.url}
            self._publish(AnswerSources(
                tuple((label, *passage.source) for label, passage in sources),
                tuple((label, page.url, page.fetched) for label, passage in sources if (page := pages.get(passage.document_id)))))
        self._gain_feather()
        self._readings = [*self._readings, (text, answer)][-_READINGS_KEPT:]
        self.study_documents()  # goes on after this answer, also with files that changed

    async def _find_passages(self, text: str, spoken: bool, readings: Sequence[tuple[str, str]]) -> Sequence[Passage]:
        """What the documents say about it. ``readings``: the questions and answers before this one."""
        if not self._library.documents:
            raise DocumentError("add a document first / ⟨أضيفي|أضف⟩ مستنداً أولاً")
        await self._refresh_documents()
        passages = self._library.everything()
        if not passages and self._library.next_scan() is not None:
            raise DocumentError("the scanned pages are still being read, ask again in a moment / "
                                "ما زلت أقرأ الصفحات المصوّرة، ⟨اسأليني|اسألني⟩ بعد قليل")
        if passages is None and (vectors := await self._question_vectors(text, readings)):
            passages = self._library.find_by_meaning(text, vectors)
        if passages is None:
            passages = self._library.find(text, await self._suggest_words(text, spoken, readings))
        return passages

    async def _question_vectors(self, text: str, readings: Sequence[tuple[str, str]]) -> list[list[float]]:
        """Vectors to search with; none if passages have no vectors yet or there is no embedding model."""
        missing = self._library.without_vectors() if self._by_meaning else []
        if not self._by_meaning or len(missing) > _FEW_PASSAGES:
            return []
        try:
            if missing:
                await self._embed_passages(missing)
            if not self._by_meaning:
                return []
            # "And when does it end?" means nothing alone, so it is also searched with the question before.
            return await self._model.embed([text, *(f"{asked}\n{text}" for asked, _ in readings[-1:])])
        except OllamaUnavailable:
            raise
        except ModelError as exc:
            log.warning("this question is searched by words: %s", exc)
            self._by_meaning = not isinstance(exc, ModelMissing)
            return []

    async def _suggest_words(self, text: str, spoken: bool, readings: Sequence[tuple[str, str]]) -> str:
        try:
            reply = await self._model.complete(
                build_word_messages(text, readings), WORDS_SCHEMA, voice=spoken)
        except OllamaUnavailable:
            raise
        except ModelError as exc:
            log.warning("searching with the words of the question only: %s", exc)
            return ""
        return read_words(reply)

    # ---------------------------------------------------- a folder of code

    async def _show_project(self, folder: str) -> None:
        try:
            project = await self._open_project(folder)
            seen = await asyncio.to_thread(project.overview)
        except ProjectError as exc:
            self._publish(ErrorEvent("other", str(exc)))
            return
        self._publish(ProjectOpened(folder, seen.name, seen.files, seen.languages, seen.start, seen.more))

    async def _open_project(self, folder: str) -> Project:
        """The project with its present files. Another folder starts another talk."""
        project = self._project
        if project is not None and project.folder == Path(folder).expanduser().resolve():
            await asyncio.to_thread(project.refresh)
            return project
        project = await asyncio.to_thread(Project, Path(folder))
        self._project, self._project_talk = project, []
        return project

    async def _run_project(self, text: str, folder: str) -> None:
        """Let the local model look through the folder. Neither the screen nor an outside agent is used."""
        self._set_state(AgentState.THINKING)
        project = await self._open_project(folder)

        def tell(look: Look) -> None:
            self._publish(ProjectStep(look.kind, look.what, look.count, look.start))

        answer = await answer_about(project, text, self._project_talk, self._model, tell, self.persona)
        self._publish(AnswerDone(show_places(answer.text)))
        if answer.checked or answer.unchecked:
            self._publish(ProjectSources(answer.checked, answer.unchecked))
        self._gain_feather()
        if self._project is project:  # another folder may have been opened meanwhile
            self._project_talk = [*self._project_talk, (text, answer.text)][-_READINGS_KEPT:]

    # ---------------------------------------------------- this computer

    async def _run_checkup(self, text: str, spoken: bool) -> None:
        """Answer from the hardware readings. Nothing on the screen is used."""
        self._set_state(AgentState.THINKING)
        if self._system is None:
            raise PlatformError("this computer's readings are not available / قراءات هذا الجهاز غير متاحة")
        status = await self._system.read()
        self._publish(SystemReading(status))
        messages = self._dress(build_system_messages(text, status, self._checkups[-_CHECKUPS_KEPT:]))
        answer = await self._stream_answer(messages, voice=spoken)
        self._publish(AnswerDone(answer))
        self._gain_feather()
        self._checkups = [*self._checkups, (text, answer)][-_CHECKUPS_KEPT:]

    def _watch_computer(self, on: bool) -> None:
        if self._watching is not None:
            self._watching.cancel()
            self._watching = None
        if on and self._system is not None:
            self._watching = asyncio.create_task(self._keep_reading(self._system))

    async def _keep_reading(self, system: SystemMonitor) -> None:
        while True:
            try:
                self._publish(SystemReading(await system.read()))
            except Exception:  # noqa: BLE001 - one bad reading must not stop the gauges
                log.exception("could not read the computer's state")
            await asyncio.sleep(_READING_SECONDS)

    # ---------------------------------------------------- Suhail

    async def _run_suhail(self, text: str) -> None:
        """Talk with the character. Never sees the screen, and nothing said to him is stored."""
        self._set_state(AgentState.THINKING)
        if (care := care_for(text, self.address)) is not None:
            answer = await self._recite(care, Feeling.SAD, pause=0.0)
        elif (meaning := name_for(text, self.address, self.companion)) is not None:
            answer = await self._recite(meaning, Feeling.PROUD, pause=_TELLING_PAUSE)
        elif (told := chapter_for(text, self._diary.diary, self.address, self.companion)) is not None:
            feeling, chapter = told
            answer = await self._recite(chapter, feeling, pause=_TELLING_PAUSE)
            self._diary.save()
        else:
            answer = await self._improvise(text)
        self._publish(AnswerDone(answer))
        self._tales = [*self._tales, (text, answer)][-_TALES_KEPT:]
        self._gain_feather()

    async def _recite(self, text: str, feeling: Feeling, pause: float) -> str:
        """Say a written text word by word, so it can be followed like speech."""
        self._set_state(AgentState.ANSWERING)
        self._publish(SuhailFeels(feeling.value))
        for word in re.findall(r"\S+\s*", text):
            self._publish(AnswerChunk(word))
            await self._sleep(pause)
        return text

    async def _improvise(self, text: str) -> str:
        reader, parts = FeelingReader(), []
        messages = build_messages(text, self._tales, self._diary.diary, self.address, self.companion)
        # Always the voice model: its Arabic and its hold on the story are clearly better.
        async for chunk in self._model.chat_stream(messages, voice=True, temperature=_TALE_TEMPERATURE):
            waiting = not parts
            said = reader.feed(chunk)
            if said:
                self._say_as_suhail(said, reader, parts, first=waiting)
        if not parts and (rest := reader.finish()):
            self._say_as_suhail(rest, reader, parts, first=True)
        answer = "".join(parts).strip()
        if not answer:
            raise InvalidModelOutput("⟪Luna|Leo⟫ could not find the words; ask again / ⟪لم تجد لونا كلماتها|لم يجد ليو كلماته⟫، ⟨اسألي|اسأل⟩ مرة أخرى")
        return answer

    def _say_as_suhail(self, said: str, reader: FeelingReader, parts: list[str], first: bool) -> None:
        if first:
            self._set_state(AgentState.ANSWERING)
            if reader.feeling is not None:
                self._publish(SuhailFeels(reader.feeling.value))
        parts.append(said)
        self._publish(AnswerChunk(said))

    def _gain_feather(self) -> None:
        """Every answered question leaves him a feather of light (a count, nothing else)."""
        self._diary.diary.feathers += 1
        self._diary.save()

    # ---------------------------------------------------- outside agents

    async def _run_outside(
        self, text: str, capture: _Capture | None, target: AgentTarget, spoken: bool
    ) -> None:
        """Let Claude Code or OpenCode answer, after the user agreed to what is sent."""
        self._set_state(AgentState.THINKING)
        if self._agents is None:
            raise AgentError("outside agents are not available here")
        if capture is not None and is_private(capture.app):
            raise AgentError(f"nothing from {capture.app} is ever sent to an outside agent")
        screen = None
        if capture is not None:
            screen = self._session.observe(
                capture.frame, capture.text, capture.app, capture.title, self._clock())
            self._last_window = (screen.app, screen.title)
            self._publish(ScreenContext(_screen_ref(screen)))
        recent = self._session.history[-self._limits.history_steps:] if self._limits.history_steps > 0 else []
        history = [exchange for exchange in recent if not exchange.private]
        with_screen = await self._agree_to_share(target, screen, history)
        if with_screen is None:
            self._finish("rejected", "Nothing was sent / لم يُرسل شيء")
            return

        self._set_state(AgentState.THINKING)
        request = AgentRequest(
            kind=target.kind,
            model=target.model,
            prompt=build_agent_prompt(
                text, screen.text if screen is not None else "", history,
                has_folder=bool(target.folder), allow_edits=target.allow_edits, spoken=spoken),
            image_b64=frame_to_png_b64(screen.frame) if screen is not None and with_screen else None,
            folder=Path(target.folder) if target.folder else None,
            allow_edits=target.allow_edits,
        )
        self._write({
            "event": "shared", "agent": target.kind, "model": target.model, "app": screen.app if screen else "",
            "characters": len(request.prompt), "screenshot": request.image_b64 is not None,
            "folder": target.folder, "edits": target.allow_edits,
        })
        answer = await self._stream_outside(request)
        self._publish(AnswerDone(answer))
        self._gain_feather()
        note = None
        if self._memory is not None and screen is not None:
            note = self._memory.add(screen.app, screen.title, text, answer, content_hash(screen.text))
        self._session.remember(text, answer, screen, keep=self._limits.history_steps, note=note)
        self._shared[target.kind, _exchange_key(self._session.history[-1])] = False  # it wrote this one

    async def _stream_outside(self, request: AgentRequest) -> str:
        assert self._agents is not None
        parts: list[str] = []
        async with contextlib.aclosing(self._agents.run(request)) as updates:
            async for update in updates:
                if isinstance(update, AgentActivity):
                    self._publish(AgentStatus(update.text))
                    continue
                if not parts:
                    self._set_state(AgentState.ANSWERING)
                parts.append(update.text)
                self._publish(AnswerChunk(update.text))
        answer = "".join(parts).strip()
        if not answer:
            raise AgentError("the agent finished without an answer")
        return answer

    async def _agree_to_share(
        self, target: AgentTarget, screen: ScreenView | None, history: Sequence[Exchange]
    ) -> bool | None:
        """Ask about whatever this agent has not been given in this chat yet.

        Returns whether the screenshot goes along, or None when the user refused. Edits are asked
        about every time.
        """
        window_key = f"window:{content_hash(screen.text) or image_hash(screen.frame)}" if screen else "no window"
        keys = [window_key, f"folder:{target.folder}", *map(_exchange_key, history)]
        if not target.allow_edits and all((target.kind, key) in self._shared for key in keys):
            return self._shared[target.kind, window_key]

        has_text = screen is not None and bool(screen.text)
        self._publish(ShareProposed(
            target.label,
            window=(screen.title or screen.app) if has_text else "",
            characters=len(screen.text) if has_text else 0,
            earlier=len(history),
            folder=target.folder,
            edits=target.allow_edits,
            can_attach_screen=screen is not None,
            # Without text the screenshot is all the agent could go by. It is not suggested for an
            # unknown window: that can be a password manager that does not say its name.
            attach_screen=screen is not None and not has_text and bool(screen.app),
        ))
        if not await self._await_approval():
            return None
        attach = self._attach_screen and screen is not None
        self._shared.update({(target.kind, key): attach for key in keys})
        return attach

    def _recall(self, question: str, screen: ScreenView, session: ScreenSession | None = None) -> Recall:
        """Notes from earlier chats about this window that are not in the current chat."""
        history = (session or self._session).history
        if self._memory is None:
            return Recall()
        return self._memory.recall(
            screen.app, screen.title, question, exclude=[e.note for e in history])

    def _forget(self, scope: str) -> None:
        if self._memory is None:
            return
        count = self._memory.forget_all() if scope == "all" else self._memory.forget_window(*self._last_window)
        self._publish(NotesForgotten(count))

    def _ask_messages(
        self,
        text: str,
        screen: ScreenView | None,
        recall: Recall,
        session: ScreenSession | None = None,
        spoken: bool = False,
    ) -> list[Message]:
        session = session or self._session
        history, keep = session.history, self._limits.history_steps
        memory = ""
        if self._memory is not None and screen is not None:
            memory = format_memory(recall, self._memory.now(), content_hash(screen.text))
        if screen is not None and any(e.screen not in (None, screen.number) for e in history):
            return self._dress(build_session_messages(text, screen, session.earlier, history, keep,
                                                      memory=memory, spoken=spoken))
        return self._dress(build_ask_messages(
            text,
            frame_to_png_b64(screen.frame) if screen is not None else None,
            screen.frame.size if screen is not None else None,
            history=[(e.question, e.answer) for e in history],
            max_history=keep,
            window_text=screen.text if screen is not None else "",
            memory=memory,
            spoken=spoken,
        ))

    async def _read_window(self) -> WindowText | None:
        """What the front window says about itself, to go with the screenshot."""
        if self._ui_tree is None:
            return None
        try:
            return await self._ui_tree.read_window(
                app_hint=self._window_hint, title_hint=self._window_title_hint)
        except PlatformError as exc:
            log.debug("window text unavailable: %s", exc)
            return None

    async def _try_grab_frame(self) -> Frame | None:
        """Grab a frame for ask mode; fall back to text-only if capture is unavailable."""
        if self._screen is None:
            return None
        try:
            return await self._grab_frame()
        except PlatformError as exc:
            log.warning("screen capture failed, answering text-only: %s", exc)
            return None

    async def _stream_answer(self, messages: list[Message], voice: bool = False, model: str = "") -> str:
        parts: list[str] = []
        chosen = {"model": model} if model else {}
        async for chunk in self._model.chat_stream(messages, voice=voice, **chosen):
            if not parts:
                self._set_state(AgentState.ANSWERING)
            parts.append(chunk)
            self._publish(AnswerChunk(chunk))
        return "".join(parts)

    # ------------------------------------------------------------ linked phones

    def document_names(self) -> tuple[str, ...]:
        return tuple(document.name for document in self._library.documents)

    async def ask_from_phone(self, question: PhoneQuestion, tell: Callable[[PhoneEvent], None]) -> None:
        """Answer a linked phone and report to ``tell`` alone. Returns at the end of the answer.

        This is a path of its own, because a question on the desktop looks at the screen and joins the
        chat there. Cancelling the caller stops the question.
        """
        if self._task is not None and not self._task.done():
            tell(PhoneEvent("error", self._say(_MSG_BUSY), kind="busy"))
            return
        self._interrupt_reading()
        self._drop_head_start()
        self._task_looks = False
        task = self._task = asyncio.create_task(self._answer_phone(question, tell))
        self._publish(PhoneActivity(True))
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError:
            task.cancel()
            await asyncio.wait({task})
            raise
        finally:
            self._publish(PhoneActivity(False))
        if task.cancelled():
            tell(PhoneEvent("error", "Stopped", kind="stopped"))
        elif (exc := task.exception()) is not None:
            tell(self._phone_failure(exc))

    def _phone_failure(self, exc: BaseException) -> PhoneEvent:
        if isinstance(exc, PhoneProblem):
            return PhoneEvent("error", self._say(str(exc)), kind=exc.kind)
        if not isinstance(exc, (ModelError, DocumentError)):
            log.error("unexpected error while answering a phone", exc_info=exc)
        kind = error_event_for(exc).kind if isinstance(exc, ModelError) else "other"
        return PhoneEvent("error", self._say(str(exc) or type(exc).__name__),
                          kind=kind if kind in ("ollama_down", "model_missing") else "other")

    async def _answer_phone(self, question: PhoneQuestion, tell: Callable[[PhoneEvent], None]) -> None:
        tell(PhoneEvent("thinking"))
        photo = await asyncio.to_thread(open_photo, question.photo) if question.photo is not None else None
        text, spoken = question.text, question.wav is not None
        if question.wav is not None:
            text = await self._hear_phone(question.wav)
            tell(PhoneEvent("heard", text))
        history = question.history[-HISTORY_KEPT:]
        passages: Sequence[Passage] = ()
        if photo is None and question.documents:
            if not self._library.documents:
                raise PhoneProblem("no_documents", "no document was added on the computer / لم يُضف أي مستند على الحاسوب")
            passages = await self._find_passages(text, spoken, history)
            messages = build_document_messages(text, passages, history)
        else:
            messages = build_phone_messages(text, *(photo or (None, None)), history, spoken=spoken)
        parts: list[str] = []
        async for chunk in self._model.chat_stream(self._dress(messages), voice=spoken):
            parts.append(chunk)
            tell(PhoneEvent("chunk", chunk))
        answer = "".join(parts)
        if sources := cited(answer, passages):
            tell(PhoneEvent("sources", sources=tuple((label, *passage.source) for label, passage in sources)))
        tell(PhoneEvent("done", readable(answer)))
        if passages:
            self.study_documents()

    async def _hear_phone(self, recording: bytes) -> str:
        wav = await asyncio.to_thread(trim_to_speech, recording)
        if wav is None:
            raise PhoneProblem("no_speech", _MSG_NO_SPEECH)
        if not (text := await self._transcribe(wav)):
            raise PhoneProblem("bad_audio", _MSG_BAD_AUDIO)
        return text

    # ------------------------------------------------------------ copied texts

    async def _run_tool(self, intent: ToolIntent) -> None:
        """Nothing of a copied text is stored, and it never reaches an outside agent."""
        self._set_state(AgentState.THINKING)
        text = intent.text.strip()
        if intent.kind == "scam":
            answer = await self._check_for_scam(text)
        else:
            answer = ""
            special = text_tools.build_translategemma_messages(text) if intent.kind == "translate" and intent.model else None
            translating = intent.kind == "translate"
            usual = (text_tools.build_translation_messages(text) if translating
                     else self._dress(text_tools.build_tool_messages(intent.task, text, self.language)))
            if intent.model and (special or not translating):
                try:
                    answer = await self._stream_answer(special or usual, model=intent.model)
                except ModelMissing as exc:
                    log.info("the usual model does it: %s", exc)
            if not answer:
                answer = await self._stream_answer(usual)
        self._publish(AnswerDone(answer))
        if intent.kind != "scam":
            self._publish(ToolFinished(intent.kind, answer))
        self._gain_feather()

    async def _check_for_scam(self, text: str) -> str:
        signs = scam.find_signs(text)
        opinion, why = "none", []
        try:
            reply = await self._model.complete(scam.build_scam_messages(text, self.language), scam.SCHEMA)
            opinion, why = scam.read_opinion(reply)
        except ModelError as exc:  # the rules work without it
            log.warning("the message was judged by its signs only: %s", exc)
        level = scam.judge(signs, opinion)
        self._set_state(AgentState.ANSWERING)
        self._publish(ScamChecked(level))
        answer = self._say(scam.explain(level, signs, why if level != "none" else [], self.language))
        self._publish(AnswerChunk(answer))
        return answer

    # ------------------------------------------------------------ lectures and lessons

    async def _run_lecture(self, path: Path) -> None:
        """Hear or read a lecture, take notes on its parts if it is long, and sum it up."""
        self._set_state(AgentState.THINKING)
        spoken = path.suffix.lower() in AUDIO_FILES
        text = await (self._hear_lecture(path) if spoken else self._read_lecture(path))
        if not text.strip():
            raise DocumentError(f"{path.name}: I found no words in it / لم أجد كلاماً في هذا الملف")
        lecture = study.Lecture(path.name, text)
        parts = study.split_lecture(text)
        if len(parts) > 1:
            notes = []
            for number, part in enumerate(parts, 1):
                self._publish(WorkProgress("noting", number - 1, len(parts)))
                messages = study.build_notes_messages(part, number, len(parts), self.language)
                notes.append("".join([chunk async for chunk in self._model.chat_stream(messages)]))
            lecture.notes = "\n\n".join(notes)
        self._publish(WorkProgress("", 1, 1))
        messages = study.build_summary_messages(lecture.material, self.language, bool(lecture.notes), spoken)
        answer = await self._stream_answer(messages)
        self._lecture, self._lesson = lecture, None
        self._publish(AnswerDone(answer))
        self._publish(ToolFinished("lecture", answer))
        self._publish(LectureReady(path.name))
        self._gain_feather()

    async def _hear_lecture(self, path: Path) -> str:
        if self._read_audio is None:
            raise DocumentError("recordings cannot be read here / لا يمكن قراءة التسجيلات هنا")
        pieces = await self._read_audio(path)
        heard = []
        for number, piece in enumerate(pieces):
            self._publish(WorkProgress("hearing", number, len(pieces)))
            wav = trim_to_speech(piece)  # silence makes the model invent words
            if wav is None:
                continue
            words = (await self._model.transcribe(wav)).strip()
            if not is_prompt_echo(words, TRANSCRIBE_PROMPT):
                heard.append(words)
        return study.join_heard(heard)

    async def _read_lecture(self, path: Path) -> str:
        if self._read_document is None:
            raise DocumentError("documents cannot be read here / لا يمكن قراءة المستندات هنا")
        document = await asyncio.to_thread(self._read_document, path)
        pages = list(document.pages)
        scans = document.scans[:study.MAX_SCANS] if self._picture_of_page is not None else ()
        for number, page in enumerate(scans):
            self._publish(WorkProgress("reading", number, len(scans)))
            picture = await asyncio.to_thread(self._picture_of_page, path, page)
            pages[page] = await self._model.read_page(picture, SCAN_PROMPT)
        return "\n\n".join(pages)

    async def _run_lesson(self, intent: LessonIntent) -> None:
        self._set_state(AgentState.THINKING)
        if intent.start == "lecture" and self._lecture is not None:
            self._lesson = study.Lesson(self._lecture.material)
        elif intent.start or self._lesson is None:
            capture = await self._capture()
            if not self._may_look:
                raise PlatformError(_MSG_NOT_LOOKING)
            if capture is None:
                raise PlatformError("I cannot see the screen, so give me a file with a lecture instead / "
                                    "لا أرى الشاشة، ⟨فاختاري|فاختر⟩ ملف محاضرة بدلاً منها")
            self._lesson = study.Lesson(capture.text, capture.frame)
        lesson = self._lesson
        messages = self._dress(study.build_lesson_messages(lesson, intent.text, self.language))
        answer = await self._stream_answer(messages)
        lesson.remember(intent.text, answer)
        self._publish(AnswerDone(answer))
        self._gain_feather()

    # ------------------------------------------------------------ agent loop

    async def _run_agent(self, goal: str) -> None:
        if not self._may_look:
            raise PlatformError(_MSG_NOT_LOOKING)
        if (self._screen is None or self._input is None) and self._ensure_platform is not None:
            await self._ensure_platform()
        if self._screen is None or self._input is None:
            self._publish(ErrorEvent("portal_denied", _MSG_NEED_PERMISSION))
            self._finish("error", _MSG_NEED_PERMISSION)
            return
        run = _AgentRun(goal=goal, started=self._clock(), app_hint=self._window_hint)
        for n in range(1, self._limits.max_steps + 1):
            await self._agent_step(run, n)
            if self._finished:
                return
        self._finish("limit", "step limit reached")

    async def _agent_step(self, run: _AgentRun, n: int) -> None:
        """One Observe -> Plan -> (approve) -> Act -> Verify round. Calls _finish to end the task."""
        if self._clock() - run.started > self._limits.max_seconds:
            self._finish("limit", "time limit reached")
            return
        self._set_state(AgentState.THINKING)
        frame = await self._observe(run)
        step = await self._plan(run, frame)
        if step is None:
            return
        self._set_state(AgentState.PROPOSING)
        if step.action.type in TERMINAL_ACTIONS:
            self._finish_terminal(step)
            return
        element = run.ui.get(step.action.element) if run.ui is not None else None
        run.target = element.describe() if element is not None else None
        verdict = await self._propose(run, n, frame, step, element)
        if not await self._authorize(run, n, step, verdict):
            return
        if not await self._act(run, n, frame, step, verdict, element):
            return
        await self._verify(run, step, frame)

    async def _observe(self, run: _AgentRun) -> Frame:
        if run.frame is None:
            run.frame = await self._grab_frame()
        run.ui = await self._snapshot(run)
        return run.frame

    async def _snapshot(self, run: _AgentRun) -> UiSnapshot | None:
        """The UI elements for this step; None (vision only) when the tree is unavailable."""
        if self._ui_tree is None:
            return None
        try:
            return await self._ui_tree.snapshot(app_hint=run.app_hint)
        except Exception:  # noqa: BLE001 - the screenshot alone still works
            log.exception("could not read the UI elements")
            return None

    async def _plan(self, run: _AgentRun, frame: Frame) -> Step | None:
        messages = build_agent_messages(
            run.goal,
            run.steps,
            frame_to_png_b64(frame),
            frame.size,
            self._limits.history_steps,
            ui=run.ui,
        )
        try:
            return _prefer_element_action(await self._model.plan_step(messages, frame.size), run.ui)
        except InvalidModelOutput as exc:
            self._publish(ErrorEvent("model_output", str(exc) or _MSG_BAD_STEP))
            self._finish("ask_user", _MSG_BAD_STEP)
            return None

    def _finish_terminal(self, step: Step) -> None:
        action = step.action
        text = action.text or ""
        if action.type == "answer":
            self._publish(AnswerDone(text))
            self._finish("done", text)
        elif action.type == "done":
            self._finish("done", text or "Done")
        else:
            self._finish("ask_user", text)

    # -- propose / authorize

    async def _propose(
        self, run: _AgentRun, n: int, frame: Frame, step: Step, element: UiElement | None
    ) -> Verdict:
        if step.action.type in ELEMENT_ACTIONS:
            # The element's own name is the real label: no need to ask the model to read it.
            preview, target_text = None, element.name if element is not None else None
        else:
            preview = self._preview(frame, step)
            target_text = await self._read_target(preview)
        window = await self._active_window()
        verdict = self._policy.evaluate(
            step,
            last_action=run.last_action,
            target_text=target_text,
            window_title=window.title if window else None,
            window_app=window.app if window else None,
            element=element,
            app_id=self._app_id(step),
        )
        screen_xy = self._screen_xy(frame, step)
        target = _describe_target(step, element)
        self._publish(ActionProposed(step, verdict.decision, verdict.reason, screen_xy, preview, target))
        self._write_audit(
            "proposed", run, n, step, verdict,
            target_text=target_text, window=f"{window.app}: {window.title}" if window else None,
            **({"element": target} if target else {}),
        )
        return verdict

    def _app_id(self, step: Step) -> str | None:
        if step.action.type != "open_app" or self._input is None:
            return None
        return self._input.app_id(step.action.app or "")

    async def _active_window(self) -> WindowInfo | None:
        """The window an action would reach. The popup hides first, so then it is the one behind it."""
        if self._windows is None:
            return None
        try:
            window = await self._windows.active_window()
            if window is not None and window.app.lower() in OWN_WINDOW_APPS and self._window_hint:
                return WindowInfo(self._window_hint, self._window_title_hint or "")
            return window
        except Exception:  # noqa: BLE001 - unknown window, the other rules still apply
            log.exception("could not read the active window")
            return None

    async def _read_target(self, preview: bytes | None) -> str | None:
        """Ask the model what is under the point, so text-based policy rules can fire."""
        reader = getattr(self._model, "read_target", None)
        if preview is None or reader is None:
            return None
        try:
            return await reader(preview)
        except ModelError as exc:
            log.warning("could not read the click target: %s", exc)
            return None

    @staticmethod
    def _preview(frame: Frame, step: Step) -> bytes | None:
        """Crop of the sent frame with the target marked, so approval is an informed choice."""
        action = step.action
        if action.x is None or action.y is None or action.type not in (*POINTER_ACTIONS, "type"):
            return None
        try:
            return point_preview(frame, action.x, action.y)
        except Exception:  # noqa: BLE001 - a preview must never block the step
            log.exception("could not render the click preview")
            return None

    @staticmethod
    def _logical_point(frame: Frame, step: Step) -> tuple[float, float] | None:
        action = step.action
        if action.x is None or action.y is None:
            return None
        return image_to_logical(frame, action.x, action.y)

    def _screen_xy(self, frame: Frame, step: Step) -> tuple[int, int] | None:
        if step.action.type not in POINTER_ACTIONS:
            return None
        point = self._logical_point(frame, step)
        if point is None:
            return None
        return round(point[0]), round(point[1])

    async def _authorize(self, run: _AgentRun, n: int, step: Step, verdict: Verdict) -> bool:
        """Apply the policy verdict. Returns True when the step may run."""
        if verdict.decision is Decision.AUTO:
            return True
        if verdict.decision is Decision.DENY:
            self._write_audit("denied", run, n, step, verdict)
            self._finish(
                "ask_user",
                f"I can't do this step myself ({verdict.reason}). Please do it yourself.",
            )
            return False
        if await self._await_approval():
            return True
        self._write_audit("rejected", run, n, step, verdict)
        self._finish("rejected", "Step rejected")
        return False

    async def _await_approval(self) -> bool:
        future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._approval = future
        self._set_state(AgentState.AWAITING_APPROVAL)
        try:
            return await future
        finally:
            self._approval = None

    # -- act

    async def _act(
        self, run: _AgentRun, n: int, frame: Frame, step: Step, verdict: Verdict,
        element: UiElement | None = None,
    ) -> bool:
        """Execute the step. Returns False when it failed (frame is dropped, failure counted)."""
        self._set_state(AgentState.ACTING)
        try:
            self._check_not_on_own_window(frame, step)
            if self._before_act is not None:
                await self._before_act()
            try:
                await self._execute(frame, step, element)
            finally:
                if self._after_act is not None:
                    await self._after_act()
        except (PlatformError, OSError) as exc:
            self._on_action_failed(run, n, step, verdict, exc)
            return False
        self._publish(ActionExecuted(step, True))
        self._write_audit("executed", run, n, step, verdict, ok=True)
        run.failures = 0
        run.last_action = step.action
        if step.action.type == "open_app":
            run.app_hint = step.action.app
        return True

    def _on_action_failed(
        self, run: _AgentRun, n: int, step: Step, verdict: Verdict, exc: Exception
    ) -> None:
        detail = str(exc) or type(exc).__name__
        run.failures += 1
        run.frame = None
        run.steps.append(StepRecord(step, f"failed: {detail}", run.target))
        self._publish(ActionExecuted(step, False, detail))
        self._write_audit("executed", run, n, step, verdict, ok=False, error=detail)
        if run.failures >= self._limits.max_failures:
            self._finish("error", "too many failed steps")

    def _check_not_on_own_window(self, frame: Frame, step: Step) -> None:
        """Never click on DeskPilot itself: the model saw that area blacked out."""
        point = self._logical_point(frame, step)
        if point is None:
            return
        x, y = point
        for rect in self._exclusion():
            if rect.x <= x < rect.x + rect.w and rect.y <= y < rect.y + rect.h:
                raise PlatformError("the target is under the DeskPilot window")

    async def _execute(self, frame: Frame, step: Step, element: UiElement | None = None) -> None:
        action = step.action
        kind = action.type
        if kind in ELEMENT_ACTIONS:
            await self._execute_on_element(step, element)
            return
        sink = self._require_input()
        point = self._logical_point(frame, step)
        if kind in POINTER_ACTIONS:
            x, y = self._require_point(point, kind)
            button = "right" if kind == "right_click" else "left"
            await sink.click(x, y, button, 2 if kind == "double_click" else 1)
        elif kind == "type":
            if point is not None:  # focus the field the model pointed at before typing
                await sink.click(*point, "left", 1)
            await sink.type_text(action.text or "")
        elif kind == "key":
            await sink.key(action.keys or "")
        elif kind == "scroll":
            await sink.scroll(action.direction or "down", *(point or (None, None)))
        elif kind == "open_app":
            await sink.open_app(action.app or "")
        elif kind == "wait":
            await self._sleep(self._limits.wait_seconds)
        else:
            raise PlatformError(f"unsupported action {kind!r}")

    async def _execute_on_element(self, step: Step, element: UiElement | None) -> None:
        if self._ui_tree is None:
            raise PlatformError("no accessibility tree available")
        if element is None:
            raise PlatformError(f"element {step.action.element} is not in the current UI list")
        if step.action.type == "press":
            await self._ui_tree.press(element)
        else:
            await self._ui_tree.set_text(element, step.action.text or "")

    @staticmethod
    def _require_point(point: tuple[float, float] | None, kind: str) -> tuple[float, float]:
        if point is None:
            raise PlatformError(f"{kind} without coordinates")
        return point

    def _require_input(self) -> InputSink:
        if self._input is None:
            raise PlatformError("no input sink available")
        return self._input

    # -- verify

    async def _verify(self, run: _AgentRun, step: Step, before: Frame) -> None:
        self._set_state(AgentState.VERIFYING)
        await self._sleep(self._limits.settle_ms / 1000)
        after = await self._grab_frame()
        if step.action.type == "open_app":
            waited = self._limits.settle_ms
            while not frames_differ(before, after) and waited < self._limits.app_start_ms:
                await self._sleep(self._limits.settle_ms / 1000)
                waited += self._limits.settle_ms
                after = await self._grab_frame()
        outcome = self._judge_outcome(run, step, before, after)
        run.steps.append(StepRecord(step, outcome, run.target))
        run.frame = after
        if run.unchanged > self._limits.verify_retries:
            self._finish("ask_user", "The screen did not change after the action")

    @staticmethod
    def _judge_outcome(run: _AgentRun, step: Step, before: Frame, after: Frame) -> str:
        # press/set_text report success from the application itself (set_text reads the text
        # back), may change a window that is not in front, and often change only a few pixels
        # (a digit in a dark field): an unchanged screen says nothing about them. The next
        # UI ELEMENTS list shows their effect to the model.
        if step.action.type in _SCREEN_CHANGING_ACTIONS and not frames_differ(before, after):
            run.unchanged += 1
            return "ok, but the screen did not change"
        run.unchanged = 0
        return "ok"

    # ------------------------------------------------------------ plumbing

    async def _grab_frame(self) -> Frame:
        if self._screen is None:
            raise PlatformError("no screen source available")
        raw = await self._screen.grab()
        return prepare_frame(raw, self._limits.max_side, self._exclusion())

    def _set_state(self, state: AgentState) -> None:
        if state is self._state:
            return
        self._state = state
        self._publish(StateChanged(state))

    def _say(self, message: str) -> str:
        return speak(message, self.address, self.companion)

    def _dress(self, messages: list[Message]) -> list[Message]:
        """Tell the model what it specialises in and how to address the user."""
        if self.persona and messages and messages[0]["role"] == "system":
            messages[0] = {**messages[0], "content": messages[0]["content"] + self.persona}
        return messages

    def _publish(self, event: Any) -> None:
        if isinstance(event, ErrorEvent):
            event = ErrorEvent(event.kind, self._say(event.message))
        self._bus.publish(event)

    def _finish(self, reason: str, summary: str) -> None:
        """End the task: TaskFinished + audit + IDLE. Only the first call per task has effect."""
        if self._finished:
            return
        self._finished = True
        summary = self._say(summary)
        self._publish(TaskFinished(reason, summary))  # type: ignore[arg-type]
        self._write({"event": "finished", "reason": reason, "summary": summary})
        self._set_state(AgentState.IDLE)

    def _write_audit(
        self, event: str, run: _AgentRun, n: int, step: Step, verdict: Verdict, **extra: Any
    ) -> None:
        record: dict[str, Any] = {
            "event": event,
            "goal": run.goal,
            "n": n,
            "action": step.action.model_dump(exclude_none=True),
            "thought": step.thought,
            "decision": verdict.decision.value,
            "reason": verdict.reason,
        }
        record.update(extra)
        self._write(record)

    def _write(self, record: dict[str, Any]) -> None:
        try:
            self._audit_sink.write(record)
        except Exception:  # noqa: BLE001 - a broken audit sink must not abort the task
            log.exception("audit write failed")

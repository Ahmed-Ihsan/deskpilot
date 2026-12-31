"""The DeskPilot popup (HLD §4.1).

Receives ``AgentEvent`` objects from the event bus and sends ``UserIntent`` objects through
the ``send_intent`` callback. The bus listener may be called from any thread, so it only
emits a Qt signal; widgets are touched exclusively in ``_on_event`` on the GUI thread.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Protocol

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QActionGroup, QFont, QGuiApplication, QKeyEvent, QKeySequence, QRegion, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from deskpilot.core.grammar import Gender
from deskpilot.core.specialties import BUILT_IN, GENERAL, TOOLS, QuickAction, Specialty
from deskpilot.core.study_files import AUDIO_FILES, DOCUMENT_FILES
from deskpilot.core.suhail import greeting
from deskpilot.core.system_status import SystemStatus
from deskpilot.core.text_tools import MAX_CHARACTERS
from deskpilot.core.web_search import asks_for_web, only_begins_to_ask
from deskpilot.events import (
    AddDocumentsIntent,
    AddSourcesIntent,
    AnswerSources,
    SearchWebIntent,
    SetUpWebIntent,
    SourcesAdded,
    SourcesFound,
    UpdateWebIntent,
    WebSetupNeeded,
    WebStep,
    LectureIntent,
    LectureReady,
    LessonIntent,
    LibraryChanged,
    OpenProjectIntent,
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
    AgentEvent,
    AgentState,
    AgentStatus,
    AgentTarget,
    AnswerChunk,
    AnswerDone,
    ApprovalIntent,
    AudioIntent,
    ChatCleared,
    ComputerAlert,
    ErrorEvent,
    EventBus,
    ForgetIntent,
    Mode,
    NewChatIntent,
    NotesForgotten,
    PauseMemoryIntent,
    PrepareIntent,
    ScreenContext,
    ShareProposed,
    PhoneActivity,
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
from deskpilot.platform.base import Rect
from deskpilot.ui.place import WindowPlace, keep_inside, stretched
from deskpilot.ui.strings import Language, error_words, one_language, translator
from deskpilot.ui.theme import (
    AMBER,
    FONT_FAMILIES,
    GREEN,
    INK,
    MAX_TEXT,
    MIN_TEXT,
    MUTED,
    RED,
    TEXT,
    TEXT_STEP,
    USUAL_TEXT,
    accent,
    icon,
    load_fonts,
    px,
    stylesheet,
    text_size,
    use_accent,
    use_text_size,
)
from deskpilot.ui.widgets import (
    Act,
    ActionPreview,
    ActivityLine,
    ChipRow,
    Companion,
    ConversationView,
    DocumentsPanel,
    DragHeader,
    Mood,
    PermissionBar,
    ResizeHandle,
    ScreenStrip,
    SkyCard,
    SourcesPanel,
    StartView,
    SystemPanel,
    describe_action,
    phrase,
)
from deskpilot.ui.widgets.conversation import (
    ERROR_COLOR,
    MUTED_COLOR,
    OK_COLOR,
    USER_COLOR,
    WARN_COLOR,
)

log = logging.getLogger(__name__)

POPUP_WIDTH = 520
#: The window starts small and grows with the answer up to a limit; then the text scrolls.
POPUP_HEIGHT = 340
_CONVERSATION_MIN, _CONVERSATION_MAX = 156, 380
#: On a low screen, while a question waits for an answer; and the height that needs with a line of chat.
_CONVERSATION_LEAST, _ASKING_HEIGHT = 40, 500
TOP_MARGIN = 40
#: How wide the edges are that resize the window; they lie in the margins of the card.
_EDGE, _CORNER = 7, 20
_LEFT, _RIGHT, _BOTTOM = Qt.Edge.LeftEdge, Qt.Edge.RightEdge, Qt.Edge.BottomEdge
#: Native Wayland does not say when the user lets go of an edge; this long without a change does.
_SETTLED_MS = 800

#: Colour of the running light in each state (None: nothing is running; "accent": the companion's own).
_ACCENT = "accent"
_STATE_COLOR: dict[AgentState, str | None] = {
    AgentState.IDLE: None,
    AgentState.LISTENING: GREEN,
    AgentState.THINKING: _ACCENT,
    AgentState.ANSWERING: _ACCENT,
    AgentState.PROPOSING: _ACCENT,
    AgentState.AWAITING_APPROVAL: AMBER,
    AgentState.ACTING: GREEN,
    AgentState.VERIFYING: GREEN,
}


_FEELING: dict[str, Act] = {
    "happy": Act.HAPPY, "sad": Act.SAD, "shy": Act.SHY, "love": Act.LOVE, "curious": Act.TILT, "proud": Act.PROUD}
_MOOD: dict[AgentState, Mood] = {
    AgentState.IDLE: Mood.IDLE,
    AgentState.LISTENING: Mood.LISTENING,
    AgentState.THINKING: Mood.THINKING,
    AgentState.ANSWERING: Mood.TALKING,
    AgentState.PROPOSING: Mood.THINKING,
    AgentState.AWAITING_APPROVAL: Mood.WAITING,
    AgentState.ACTING: Mood.WORKING,
    AgentState.VERIFYING: Mood.THINKING,
}
#: How far the companion's head stands out above the window, and how often it hears the microphone.
_OVERHANG = 54
_LEVEL_MS = 40
#: The header is never lower, also with small text: the companion stands on its lower edge.
_HEADER = 34


class RecorderLike(Protocol):
    """Push-to-talk microphone. ``start`` may raise if the mic is unavailable."""

    def start(self) -> None: ...

    def stop(self) -> bytes: ...

    def cancel(self) -> None: ...


#: Unread places listed in the warning below an answer.
_PLACES_SHOWN = 4


class Popup(QWidget):
    _event_received = Signal(object)
    #: the hide button; whoever shows the popup also hides it
    hide_requested = Signal()
    #: the off button; the app ends, it does not only hide
    quit_requested = Signal()
    #: the user allows a look at the screen
    screen_allowed = Signal()
    #: the eye: whether DeskPilot may look at the screen at all
    seeing_changed = Signal(bool)
    #: the id of a specialty; one to delete; a new one is wanted; the first start is wanted again
    pack_chosen = Signal(str)
    pack_removed = Signal(str)
    pack_wanted = Signal()
    setup_wanted = Signal()
    #: link phones, or remove them
    phones_wanted = Signal()

    def __init__(
        self,
        bus: EventBus,
        send_intent: Callable[[UserIntent], None],
        recorder: RecorderLike | None = None,
        parent: QWidget | None = None,
        agents: Sequence[AgentTarget] = (),
        language: Language = "en",
        opacity: float = 0.82,
        place: WindowPlace | None = None,
        companion: bool = False,
        can_control: bool = True,
        who: str = "luna",
        address: Gender = "f",
        pack: Specialty = GENERAL,
        custom: Sequence[Specialty] = (),
        sees: bool = True,
        web_ready: bool = False,
    ) -> None:
        super().__init__(parent)
        self._phone_active = False  # a linked phone is being answered
        use_accent(who)
        self._who, self._address = who, address
        self._voice: Gender = "m" if who == "leo" else "f"
        self._pack, self._custom = pack, tuple(custom)
        self._in_lesson = False
        self._looking = True  # the question at work is about the screen
        self._result = ""  # of a text tool, for the copy button
        self._offer: tuple[str, ...] = ()
        self._language = language
        self._can_control = can_control
        self._sees = sees
        self._web_ready = web_ready
        self._web_request = ""  # what sources were added for
        self._told = ""  # the last error, which the end of the task repeats
        self._t = translator(language, address, self._voice)
        self._place = place or WindowPlace()
        self._send_intent = send_intent
        self._agent: AgentTarget | None = None
        self._folder = ""
        self._sharing = False
        self._with_suhail = False
        self._with_computer = False
        self._with_documents = False
        self._reading_documents = False
        self._project = ""  # the folder of code that is asked about
        self._strained: set[str] = set()
        self._felt = False
        self._overhang = _OVERHANG if companion else 0
        self._pending_act: Act | None = None
        self._state = AgentState.IDLE  # of the core; listening is shown on top of it
        use_text_size(self._largest_text(self._place.text))
        self._recorder = recorder
        self._recording = False
        self._chunks_seen = False
        self._typed = False
        self._last_question = ""

        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # macOS hides tool windows of a program that is not in front; this one has to stay.
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setMinimumSize(px(POPUP_WIDTH), self._minimum_height)
        self.resize(self.minimumSize())
        self._hidden_for_action = False
        load_fonts()
        font = QFont(self.font())
        font.setFamilies(FONT_FAMILIES)
        self.setFont(font)
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if language == "ar" else Qt.LayoutDirection.LeftToRight)
        self.setStyleSheet(stylesheet(text_size()))

        self._build_ui(agents, opacity)
        self._build_text_keys()
        self._wire_signals()
        self._init_mic()
        self._apply_state(AgentState.IDLE)
        self._fit_height()

        # The bus may call us from a worker thread: only emit; the connection is queued
        # automatically when emitted from another thread.
        self._event_received.connect(self._on_event)
        unsubscribe = bus.subscribe(self._event_received.emit)
        self.destroyed.connect(lambda *_: unsubscribe())

    # ------------------------------------------------------------ construction

    def _build_ui(self, agents: Sequence[AgentTarget], opacity: float) -> None:
        card = SkyCard(self, opacity, "lion" if self._who == "leo" else "moon")
        card.setObjectName("card")
        self._card = card
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, self._overhang, 0, 0)
        # Height is managed by ``_fit_height``; don't let the layout pin a stale minimum.
        outer.setSizeConstraint(QVBoxLayout.SizeConstraint.SetNoConstraint)
        outer.addWidget(card)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 10, 16, 14)
        layout.setSpacing(10)
        self._build_header(layout)

        self.permission = PermissionBar(self._t)
        self.permission.allowed.connect(self.screen_allowed)
        layout.addWidget(self.permission)
        self.screens = ScreenStrip(self._t)
        layout.addWidget(self.screens)
        self.gauges = SystemPanel(self._t)
        layout.addWidget(self.gauges)
        self.documents = DocumentsPanel(self._t)
        self.documents.add_clicked.connect(self._pick_documents)
        self.documents.remove_clicked.connect(lambda i: self._send_intent(RemoveDocumentIntent(i)))
        self.documents.web_clicked.connect(self._search_web)
        layout.addWidget(self.documents)
        self.sources = SourcesPanel(self._t)
        self.sources.setup_wanted.connect(self._set_up_web)
        self.sources.chosen.connect(self._add_sources)
        self.sources.cancel_button.clicked.connect(self._fit_height)
        layout.addWidget(self.sources)
        self.setAcceptDrops(True)

        self.conversation = ConversationView()
        self.conversation.set_words(self._t("code_copy"), self._t("code_copied"), self._t("code_plain"))
        self.start = StartView(self._t)
        self.start.show_pack(self._pack, self._language)
        self.start.chosen.connect(self._start_with)
        self.conversation.set_start(self.start)
        self.conversation.filled.connect(card.set_quiet)
        layout.addWidget(self.conversation, 1)

        self.preview = ActionPreview(self._t, language=self._language, address=self._address)
        self.approve_button = self.preview.approve_button
        self.reject_button = self.preview.reject_button
        layout.addWidget(self.preview)
        self.chips = ChipRow(self._t)
        self.chips.pressed.connect(self._chip_pressed)
        layout.addWidget(self.chips)

        self._build_composer(layout, agents)
        self._choose_agent(None)
        self._build_handles()
        self._build_companion()

    def _build_handles(self) -> None:
        """The edges and corners to drag; the top one moves the window instead."""
        self._stretch_from: QRect | None = None  # while an edge is held
        self.handles: dict[Qt.Edge, ResizeHandle] = {}
        for edges in (_LEFT, _RIGHT, _BOTTOM, _BOTTOM | _LEFT, _BOTTOM | _RIGHT):  # corners above edges
            handle = self.handles[edges] = ResizeHandle(edges, self)
            handle.started.connect(self._start_stretching)
            handle.pulled.connect(lambda by, edges=edges: self._stretch(edges, by))
            handle.finished.connect(lambda edges=edges: self._stop_stretching(edges))
        end = _LEFT if self.layoutDirection() is Qt.LayoutDirection.RightToLeft else _RIGHT
        self.handles[_BOTTOM | end].set_marked(True)
        self._settled = QTimer(self)
        self._settled.setSingleShot(True)
        self._settled.setInterval(_SETTLED_MS)
        self._settled.timeout.connect(lambda: self._stop_stretching(_BOTTOM | _LEFT | _RIGHT))

    def _place_handles(self) -> None:
        top, wide, high = self._overhang, self.width(), self.height()
        side = high - top - 2 * _CORNER
        self.handles[_LEFT].setGeometry(0, top + _CORNER, _EDGE, side)
        self.handles[_RIGHT].setGeometry(wide - _EDGE, top + _CORNER, _EDGE, side)
        self.handles[_BOTTOM].setGeometry(_CORNER, high - _EDGE, wide - 2 * _CORNER, _EDGE)
        self.handles[_BOTTOM | _LEFT].setGeometry(0, high - _CORNER, _CORNER, _CORNER)
        self.handles[_BOTTOM | _RIGHT].setGeometry(wide - _CORNER, high - _CORNER, _CORNER, _CORNER)

    def _build_companion(self) -> None:
        self.companion: Companion | None = None
        if not self._overhang:
            return
        self.companion = Companion(self, who=self._who, outfit=self._pack.outfit)
        self.companion.setToolTip(self._t("pet"))
        self.companion.moved.connect(self._remember_place)
        self.companion.reset.connect(self._reset_place)
        self.companion.clicked.connect(lambda: self._talk_with_suhail(not self._with_suhail))
        self._level_timer = QTimer(self)
        self._level_timer.setInterval(_LEVEL_MS)
        self._level_timer.timeout.connect(
            lambda: self.companion.mind.hear(getattr(self._recorder, "level", 0.0)))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._place_handles()
        if self._stretch_from is not None and QGuiApplication.platformName() == "wayland":
            self._settled.start()
        self._place_companion()

    def _place_companion(self) -> None:
        """On the line under the header, wherever that is."""
        if self.companion is None:
            return
        self._card.layout().activate()
        line = self._card.y() + self.activity.y()
        leading = 14
        right_to_left = self.layoutDirection() is Qt.LayoutDirection.RightToLeft
        x = self.width() - leading - self.companion.width() if right_to_left else leading
        self.companion.move(x, line - self.companion.PERCH + 1)
        self.companion.raise_()
        # Outside the card only the companion takes clicks; the rest belongs to the window below.
        self.setMask(QRegion(self._card.geometry()).united(QRegion(self.companion.geometry())))

    def _build_header(self, layout: QVBoxLayout) -> None:
        self.header = DragHeader()
        self.header.setToolTip(self._t("drag"))
        self.status_label = QLabel()
        self.status_label.setObjectName("status")
        self.documents_button = self._icon_button("document", "documents")
        self.computer_button = self._icon_button("gauge", "computer")
        self.screen_button = self._icon_button("eye", "seeing")
        self._show_seeing()
        self.memory_button = self._icon_button("memory", "memory")
        self.memory_button.setMenu(self._build_memory_menu())
        self.settings_button = self._icon_button("settings", "settings")
        self.settings_button.setMenu(self._build_settings_menu())
        self.new_chat_button = self._icon_button("new", "new_chat")
        self.hide_button = self._icon_button("hide", "hide")
        self.off_button = self._icon_button("power", "quit")
        row = QHBoxLayout(self.header)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addStrut(_HEADER)
        if self._overhang:
            row.addSpacing(Companion.SIZE.width() + 4)  # it stands here
        row.addWidget(self.status_label, 1)
        for button in (self.documents_button, self.computer_button, self.screen_button, self.memory_button,
                       self.settings_button, self.new_chat_button, self.hide_button, self.off_button):
            button.setProperty("header", "true")  # narrower, so that the state fits beside them
            row.addWidget(button)
        layout.addWidget(self.header)
        self.activity = ActivityLine()
        layout.addWidget(self.activity)

    def _build_composer(self, layout: QVBoxLayout, agents: Sequence[AgentTarget]) -> None:
        """The question, and under it who answers and what they may do."""
        self.composer = QFrame()
        self.composer.setObjectName("composer")
        self.input = QLineEdit()
        self.input.installEventFilter(self)
        self.mic_button = self._icon_button("mic", "mic")
        self.mic_button.setObjectName("mic")
        self.send_button = self._icon_button("send", "send", INK)
        self.send_button.setObjectName("send")
        self.stop_button = self._icon_button("stop", "stop", RED)
        self.stop_button.setObjectName("stop")
        question = QHBoxLayout()
        question.setSpacing(6)
        question.addWidget(self.input, 1)
        for button in (self.mic_button, self.send_button, self.stop_button):
            question.addWidget(button)

        self.agent_button = self._chip("")
        self.agent_button.setToolTip(self._t("who"))
        self.agent_button.setIcon(icon("down", MUTED, 16))
        self.agent_button.setMenu(self._build_agent_menu(agents))
        self.tools_button = self._chip(self._t("tools"))
        self.tools_button.setIcon(icon("spark", MUTED, 16))
        self.tools_button.setToolTip(self._t("tools_tip"))
        self.tools_button.setMenu(self._build_tools_menu())
        self.folder_button = self._chip("")
        self.folder_button.setIcon(icon("folder", MUTED, 16))
        self.folder_button.setToolTip(self._t("folder_tip"))
        self.edits_box = QCheckBox(self._t("edits"))
        self.mode_button = self._chip(self._t("control"))
        self.mode_button.setIcon(icon("pointer", MUTED, 16))
        self.mode_button.setCheckable(True)
        self.mode_button.setToolTip(self._t("control_tip"))
        self.mode_button.toggled.connect(
            lambda on: self.mode_button.setIcon(icon("pointer", GREEN if on else MUTED, 16)))
        options = QHBoxLayout()
        options.setSpacing(4)
        for widget in (self.agent_button, self.tools_button, self.folder_button, self.edits_box):
            options.addWidget(widget)
        options.addStretch(1)
        options.addWidget(self.mode_button)

        rows = QVBoxLayout(self.composer)
        rows.setContentsMargins(12, 8, 8, 6)
        rows.setSpacing(4)
        rows.addLayout(question)
        rows.addLayout(options)
        layout.addWidget(self.composer)

    def _icon_button(self, name: str, words: str, color: str = TEXT) -> QPushButton:
        button = QPushButton()
        button.setProperty("compact", "true")
        button.setIcon(icon(name, color))
        button.setToolTip(self._t(words))
        button.setAccessibleName(self._t(words))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    @staticmethod
    def _chip(text: str) -> QPushButton:
        button = QPushButton(text)
        button.setProperty("chip", "true")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def _build_agent_menu(self, agents: Sequence[AgentTarget]) -> QMenu:
        menu = QMenu(self)
        group = QActionGroup(menu)
        self.agent_actions = {}
        for target in (None, *agents):
            action = menu.addAction(target.label if target is not None else self._t("local"))
            action.setCheckable(True)
            action.setChecked(target is None)
            action.triggered.connect(lambda _checked, chosen=target: self._choose_agent(chosen))
            group.addAction(action)
            self.agent_actions[action.text()] = action
            if target is None and self._overhang:
                self.suhail_action = menu.addAction(self._t("suhail"))
                self.suhail_action.setCheckable(True)
                self.suhail_action.triggered.connect(lambda: self._talk_with_suhail(True))
                group.addAction(self.suhail_action)
            if target is None:
                self.computer_action = menu.addAction(self._t("computer"))
                self.computer_action.setCheckable(True)
                self.computer_action.triggered.connect(lambda: self._ask_about_computer(True))
                group.addAction(self.computer_action)
                self.documents_action = menu.addAction(self._t("documents"))
                self.documents_action.setCheckable(True)
                self.documents_action.triggered.connect(lambda: self._ask_documents(True))
                group.addAction(self.documents_action)
                self.project_action = menu.addAction(self._t("project"))
                self.project_action.setCheckable(True)
                self.project_action.triggered.connect(self._pick_project)
                group.addAction(self.project_action)
        return menu

    def _start_with(self, what: str) -> None:
        """One of the choices of an empty chat."""
        self._do(next(action for action in self._pack.actions if action.id == what))

    # ------------------------------------------------------------ specialty and tools

    def _do(self, action: QuickAction) -> None:
        if action.kind in ("ask", "teach") and not self._sees:  # these are about the screen
            self.conversation.add_line(self._t("eye_is_off"), WARN_COLOR)
            self._fit_height()
            return
        if action.kind == "documents":
            self._ask_documents(True)
        elif action.kind == "computer":
            self._ask_about_computer(True)
        elif action.kind == "lecture":
            self._pick_lecture()
        elif action.kind == "teach":
            self._start_lesson("screen", self._t("lesson_teach"))
        elif action.kind in ("text", "translate", "scam"):
            self._use_copied_text(action)
        else:
            if not self._about_screen:
                self._choose_agent(None)
                self._fit_height()
            if action.task is not None:
                self._ask(self._t.speak(action.task.of(self._language)))
        self.input.setFocus()

    def _use_copied_text(self, action: QuickAction) -> None:
        """Only read when the user presses the button, and only for the local models."""
        text = QGuiApplication.clipboard().text().strip()
        if not text:
            self.conversation.add_line(self._t("copy_first"), WARN_COLOR)
            self._fit_height()
            return
        shown = " ".join(text.split())
        shown = shown if len(shown) <= 80 else shown[:79] + "…"
        self.chips.offer(())
        label = self._t.speak(action.label.of(self._language)).rstrip("?؟")
        self.conversation.add_line(f"{label}: «{shown}»", USER_COLOR)
        if len(text) > MAX_CHARACTERS:
            self.conversation.add_line(self._t("too_long"), MUTED_COLOR)
        self._looking = False
        self._send_intent(ToolIntent(action.kind, text, action.task.of(self._language) if action.task else "",
                                     self._pack.special_model if action.special else ""))

    def _pick_lecture(self) -> None:
        kinds = " ".join(f"*{ending}" for ending in sorted(AUDIO_FILES | DOCUMENT_FILES))
        path, _ = QFileDialog.getOpenFileName(self, self._t("lecture_pick"), "", f"{self._t('lecture_files')} ({kinds})")
        if path:
            self.sum_up(path)

    def sum_up(self, path: str) -> None:
        self._choose_agent(None)
        self.chips.offer(())
        name = path.replace("\\", "/").rsplit("/", 1)[-1]
        self.conversation.add_line(self._t("lecture_start", name=name), USER_COLOR)
        self._looking = False
        self._send_intent(LectureIntent(path))
        self._fit_height()

    def _start_lesson(self, about: str, words: str) -> None:
        self._choose_agent(None)
        self._in_lesson = True
        self.agent_button.setText(self._t("lesson"))
        self.mode_button.hide()
        self.input.setPlaceholderText(self._t("lesson_ask"))
        self._say_in_lesson(words, about)

    def _say_in_lesson(self, words: str, start: str = "") -> None:
        self.chips.offer(())
        self._offer = ("go_on", "again", "quiz", "end")
        self.conversation.add_line(words, USER_COLOR)
        self._looking = start == "screen"
        self._send_intent(LessonIntent(words, start))  # type: ignore[arg-type]

    def _chip_pressed(self, name: str) -> None:
        if name == "copy":
            QGuiApplication.clipboard().setText(self._result)
            self.chips.chips["copy"].setText(self._t("copied"))
        elif name == "end":
            self._choose_agent(None)
            self.conversation.add_line(self._t("lesson_over"), MUTED_COLOR)
        elif name == "answer":
            self._ask_documents(True)
            self._ask(self._web_request)
        elif self._in_lesson:
            self._say_in_lesson(self._t(f"lesson_{name}"))
        else:
            self._start_lesson("lecture", self._t(f"lesson_{name}"))
        self._fit_height()
        self.input.setFocus()

    def _offer_next(self) -> None:
        """Once everything is quiet, show what can follow."""
        if self._offer:
            self.chips.offer(self._offer)
            self._offer = ()
            self._fit_height()

    def _build_tools_menu(self) -> QMenu:
        menu = QMenu(self)
        for action in TOOLS:
            entry = menu.addAction(icon(action.icon, TEXT, 18), self._t.speak(action.label.of(self._language)))
            entry.triggered.connect(lambda _=False, chosen=action: self._do(chosen))
        return menu

    def _build_settings_menu(self) -> QMenu:
        menu = QMenu(self)
        packs = menu.addMenu(self._t("specialty"))
        group = QActionGroup(packs)
        self.pack_actions = {}
        for pack in (GENERAL, *BUILT_IN, *self._custom):
            entry = packs.addAction(pack.name.of(self._language))
            entry.setCheckable(True)
            entry.setChecked(pack.id == self._pack.id)
            entry.triggered.connect(lambda _=False, chosen=pack.id: self.pack_chosen.emit(chosen))
            group.addAction(entry)
            self.pack_actions[pack.id] = entry
        packs.addSeparator()
        packs.addAction(self._t("specialty_new")).triggered.connect(self.pack_wanted)
        for pack in self._custom:
            packs.addAction(self._t("specialty_remove", name=pack.name.of(self._language))).triggered.connect(
                lambda _=False, chosen=pack.id: self.pack_removed.emit(chosen))
        self.size_action = menu.addAction(self._t("original_size"))
        self.size_action.setEnabled(self._place.size is not None)
        self.size_action.triggered.connect(self._reset_size)
        self._add_text_menu(menu)
        if self._web_ready:
            menu.addAction(self._t("web_update")).triggered.connect(lambda: self._send_intent(UpdateWebIntent()))
        self.phones_action = menu.addAction(self._t("phones"))
        self.phones_action.triggered.connect(self.phones_wanted)
        menu.addAction(self._t("change_companion")).triggered.connect(self.setup_wanted)
        return menu

    def set_pack(self, pack: Specialty, custom: Sequence[Specialty]) -> None:
        """Another specialty: other clothes and other buttons. The chat goes on."""
        changed = pack.id != self._pack.id
        self._pack, self._custom = pack, tuple(custom)
        self.settings_button.setMenu(self._build_settings_menu())
        self.start.show_pack(pack, self._language)
        if changed and self.companion is not None:
            self.companion.wear(pack.outfit)
        if changed and self.conversation.content_height():
            self.conversation.add_line(self._t("specialty_now", name=pack.name.of(self._language)), MUTED_COLOR)
        self._fit_height()

    def _ask_documents(self, on: bool) -> None:
        """Ask the added documents, or go back to the screen."""
        if on is self._with_documents:
            return
        self._choose_agent(None)
        if on:
            self._with_documents = True
            self.documents_action.setChecked(True)
            self.agent_button.setText(self._t("documents"))
            self.documents_button.setIcon(icon("document", accent()))
            self.mode_button.setChecked(False)
            self.mode_button.hide()
            self.screens.hide()
            self.gauges.hide()
            self.documents.show()
            self.input.setPlaceholderText(self._t("documents_ask"))
            self.conversation.add_line(self._t("documents_empty"), MUTED_COLOR)
        self._fit_height()
        self.input.setFocus()

    def _leave_documents(self) -> None:
        if self._with_documents:
            self._with_documents = False
            self.documents_button.setIcon(icon("document"))
            self.documents.hide()

    def _pick_documents(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, self._t("documents_pick"))
        self._add_documents(paths)

    def _add_documents(self, paths: Sequence[str]) -> None:
        if not paths:
            return
        self._ask_documents(True)
        self._reading_documents = True
        self.conversation.add_line(self._t("documents_reading", n=len(paths)), MUTED_COLOR)
        self._send_intent(AddDocumentsIntent(tuple(paths)))
        self._fit_height()

    # ------------------------------------------------------------ sources from the web

    def _search_web(self) -> None:
        """Search for what is typed, or begin the request that is still missing."""
        typed = self.input.text().strip()
        request = asks_for_web(typed) or typed
        if not request or only_begins_to_ask(request):
            self.input.setText(self._t("web_prefix"))
            self.input.setFocus()
            return
        self.input.clear()
        self._looking = False
        self._last_question = self._t("web_prefix") + request
        self.conversation.add_line(self._last_question, USER_COLOR)
        self._send_intent(SearchWebIntent(request))
        self._fit_height()

    def _set_up_web(self, request: str) -> None:
        self._looking = False
        self._send_intent(SetUpWebIntent(request))
        self._fit_height()

    def _add_sources(self, numbers: tuple[int, ...]) -> None:
        self._ask_documents(True)
        self._looking = False
        self._send_intent(AddSourcesIntent(numbers))
        self._fit_height()

    def _show_web_step(self, step: WebStep) -> None:
        if step.kind == "ready" and not self._web_ready:
            self._web_ready = True
            self.settings_button.setMenu(self._build_settings_menu())
        if step.kind == "phrase":
            self.sources.put_away()  # the earlier list can no longer be added
        color = {"ready": OK_COLOR, "refused": WARN_COLOR}.get(step.kind, MUTED_COLOR)
        self.conversation.add_line(self._t(f"web_step_{step.kind}", name=f"\u2068{step.what}\u2069"), color)
        self._fit_height()

    def _show_added(self, done: SourcesAdded) -> None:
        if done.added:
            self.conversation.add_line(self._t("web_added", n=done.added), OK_COLOR)
            self._web_request = done.request
            self._offer = ("answer",)
            self._react(Act.HAPPY)
        self._fit_height()

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt override
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._add_documents([url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()])
        event.acceptProposedAction()

    def _pick_project(self) -> None:
        """Choose a folder of code. The mode begins once its files are known; cancelling changes nothing."""
        folder = QFileDialog.getExistingDirectory(self, self._t("project_pick"), self._project)
        self._mark_who_answers()  # the click on the menu already moved the mark
        if folder:
            self.conversation.add_line(self._t("project_opening"), MUTED_COLOR)
            self._send_intent(OpenProjectIntent(folder))
            self._fit_height()

    def _mark_who_answers(self) -> None:
        if self._project:
            action = self.project_action
        elif self._with_suhail:
            action = self.suhail_action
        elif self._with_computer:
            action = self.computer_action
        elif self._with_documents:
            action = self.documents_action
        else:
            action = self.agent_actions[self._agent.label if self._agent is not None else self._t("local")]
        action.setChecked(True)

    def _enter_project(self, opened: ProjectOpened) -> None:
        self._choose_agent(None)
        self._project = opened.folder
        self.project_action.setChecked(True)
        self.agent_button.setText(self._t("project"))
        self.folder_button.setText(opened.name[:24])
        self.folder_button.setToolTip(opened.folder)
        self.folder_button.show()
        self.tools_button.hide()
        self.mode_button.setChecked(False)
        self.mode_button.hide()
        self.screens.hide()
        self.gauges.hide()
        self.input.setPlaceholderText(self._t("project_ask"))
        languages = self._t("and").join(f"{language} {count}" for language, count in opened.languages)
        lines = [self._t("project_files", name=opened.name, n=opened.files) + (f" · {languages}" if languages else "")]
        if opened.start:
            lines.append(self._t("project_start", names=self._t("and").join(f"\u2068{name}\u2069" for name in opened.start)))
        if opened.more:
            lines.append(self._t("project_more", n=opened.files))
        for line in lines:
            self.conversation.add_line(line, MUTED_COLOR)
        self.conversation.add_line(self._t("project_ready"), OK_COLOR)
        self._fit_height()
        self.input.setFocus()

    def _show_step(self, step: ProjectStep) -> None:
        what = " ".join(step.what.split())
        what = what if len(what) <= 70 else what[:69] + "…"
        if step.kind == "read" and step.count:
            what += f":{step.start}-{step.start + step.count - 1}"
        self.conversation.add_line(self._t(f"project_{step.kind}", name=what or "/", n=step.count), MUTED_COLOR)
        self._fit_height()

    def _show_places(self, places: ProjectSources) -> None:
        if places.checked:
            self.conversation.add_sources(self._t("sources"), [f"\u2068{place}\u2069" for place in places.checked])
        if places.unchecked:
            names = self._t("and").join(f"\u2068{place}\u2069" for place in places.unchecked[:_PLACES_SHOWN])
            if (more := len(places.unchecked) - _PLACES_SHOWN) > 0:
                names += f" (+{more})"
            self.conversation.add_line(self._t("project_unchecked", names=names), WARN_COLOR)
        self._fit_height()

    def _show_sources(self, sources, links=()) -> None:
        """Under the answer, so every letter in it can be looked up."""
        pages = {label: (url, day) for label, url, day in links}
        names = []
        mark = "\u200f" if self._language == "ar" else ""
        for label, name, page in sources:
            where = self._t("source_page", name=name, n=page) if page else f"\u2068{name}\u2069"
            if label in pages:
                where = self._t("source_fetched", where=where, n=pages[label][1])
            # Without the mark, the Latin letter turns an Arabic entry around.
            names.append(f"{mark}[{label}] {where}")
        self.conversation.add_sources(
            self._t("sources"), names, [pages.get(label, ("",))[0] for label, _, _ in sources])
        self._fit_height()

    def _ask_about_computer(self, on: bool) -> None:
        """Show the live gauges and ask about them, or go back to the screen."""
        if on is self._with_computer:
            return
        self._choose_agent(None)
        if on:
            self._with_computer = True
            self.computer_action.setChecked(True)
            self.agent_button.setText(self._t("computer"))
            self.computer_button.setIcon(icon("gauge", accent()))
            self.mode_button.setChecked(False)
            self.mode_button.hide()
            self.screens.hide()
            self.gauges.show()
            self.input.setPlaceholderText(self._t("computer_ask"))
            self.conversation.add_line(self._t("computer_empty"), MUTED_COLOR)
            self._send_intent(WatchComputerIntent(True))
        self._fit_height()
        self.input.setFocus()

    def ask_for_screen(self, ask: bool, waiting: bool = False) -> None:
        """Show or remove the question for permission to see the screen."""
        if waiting:
            self.permission.show_waiting()
        self.permission.setVisible(ask)
        self._fit_height()

    def say_screen_is_ready(self) -> None:
        self.ask_for_screen(False)
        self.conversation.add_line(self._t("see_ready"), OK_COLOR)
        self._fit_height()

    def show_computer(self) -> None:
        self._ask_about_computer(True)

    def _leave_computer(self) -> None:
        if not self._with_computer:
            return
        self._with_computer = False
        self.computer_button.setIcon(icon("gauge"))
        self.gauges.hide()
        self._send_intent(WatchComputerIntent(False))

    def _show_reading(self, status: SystemStatus) -> None:
        strain = self.gauges.show_status(status)
        if self.gauges.isHidden():  # a question about the computer asked from the screen mode
            self.screens.hide()
            self.gauges.show()
        bad = {finding.kind for finding in strain if finding.level == "bad"}
        if bad - self._strained and self.companion is not None and self._state is AgentState.IDLE:
            self.companion.play(Act.SAD)
        self._strained = bad
        self._fit_height()  # the lines under the dials can wrap or go away

    def _talk_with_suhail(self, on: bool) -> None:
        """Turn to the character, or back to the screen. The talk does not concern the screen."""
        if on is self._with_suhail or not self._overhang:
            return
        if not on:
            self._choose_agent(None)
            self.conversation.add_line(self._t("back"), MUTED_COLOR)
        else:
            self._choose_agent(None)
            self._with_suhail = True
            self.suhail_action.setChecked(True)
            self.agent_button.setText(self._t("suhail"))
            self.mode_button.setChecked(False)
            self.mode_button.hide()
            self.screens.hide()
            self.input.setPlaceholderText(self._t("suhail_ask"))
            self.companion.setToolTip(self._t("pet_back"))
            self.conversation.add_line(greeting(self._language, None, self._address, self._voice))
            self.conversation.add_line(self._t("suhail_empty"), MUTED_COLOR)
            self._send_intent(PrepareIntent(voice=True, screen=False))  # he speaks with the voice model
        self._fit_height()
        self.input.setFocus()

    def _choose_agent(self, target: AgentTarget | None) -> None:
        """Who answers from now on. The local models are the only ones that keep it all here."""
        self._agent = target
        self._with_suhail = False
        self._in_lesson = False
        self._offer = ()
        self.chips.offer(())
        self._leave_computer()
        self._leave_documents()
        self._project = ""
        self.agent_actions[target.label if target is not None else self._t("local")].setChecked(True)
        self._ask_for_question()
        if self._overhang and getattr(self, "companion", None) is not None:
            self.companion.setToolTip(self._t("pet"))
        outside = target is not None
        self.agent_button.setText(target.label if target is not None else self._t("local"))
        self._restyle(self.agent_button, "outside", outside)
        if outside:
            self.mode_button.setChecked(False)  # desktop control stays local
        self._offer_control()
        self.folder_button.setVisible(outside)
        self.folder_button.setToolTip(self._t("folder_tip"))
        self.tools_button.setVisible(not outside)
        self._set_folder(self._folder)

    def _ask_for_question(self) -> None:
        self.input.setPlaceholderText(self._t("ask" if self._sees else "ask_unseen"))

    def _offer_control(self) -> None:
        """Control needs the screen and stays with the local model."""
        self.mode_button.setVisible(self._about_screen and self._can_control and self._sees)

    def _set_seeing(self, on: bool) -> None:
        """The user's switch for the look at the screen."""
        self._sees = on
        self._show_seeing()
        if not on:
            self.mode_button.setChecked(False)
            self.screens.hide()  # an old picture would look like the current screen
            self.permission.hide()
        self._offer_control()
        if self._agent is not None or self._about_screen:
            self._ask_for_question()
        self._apply_state(AgentState.LISTENING if self._recording else self._state)
        self._fit_height()
        self.seeing_changed.emit(on)

    def _show_seeing(self) -> None:
        self.screen_button.setIcon(icon("eye") if self._sees else icon("eye-off", AMBER))
        words = self._t("seeing" if self._sees else "not_seeing")
        self.screen_button.setToolTip(words)
        self.screen_button.setAccessibleName(words)

    def _set_folder(self, folder: str) -> None:
        self._folder = folder
        name = folder.rstrip("/").rsplit("/", 1)[-1]
        self.folder_button.setText(name[:24] if folder else self._t("folder"))
        self.edits_box.setVisible(self._agent is not None and bool(folder))
        if not folder:
            self.edits_box.setChecked(False)

    def _pick_folder(self) -> None:
        """Choose a folder; cancelling the dialog goes back to none."""
        self._set_folder(QFileDialog.getExistingDirectory(self, self._t("folder_tip"), self._folder))

    @property
    def agent(self) -> AgentTarget | None:
        """The chosen outside agent with its current permissions."""
        if self._agent is None:
            return None
        return AgentTarget(self._agent.kind, self._agent.model, self._folder, self.edits_box.isChecked())

    def _build_memory_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.addAction(self._t("forget_window")).triggered.connect(
            lambda: self._send_intent(ForgetIntent("window")))
        menu.addAction(self._t("forget_all")).triggered.connect(
            lambda: self._send_intent(ForgetIntent("all")))
        menu.addSeparator()
        self.pause_memory_action = menu.addAction(self._t("pause_memory"))
        self.pause_memory_action.setCheckable(True)
        self.pause_memory_action.toggled.connect(self._pause_memory)
        return menu

    def _pause_memory(self, paused: bool) -> None:
        self.memory_button.setIcon(icon("memory-off", AMBER) if paused else icon("memory"))
        words = self._t("memory_off" if paused else "memory")
        self.memory_button.setToolTip(words)
        self.memory_button.setAccessibleName(words)
        self._send_intent(PauseMemoryIntent(paused))

    def _wire_signals(self) -> None:
        self.input.returnPressed.connect(self._submit_text)
        self.send_button.clicked.connect(self._submit_text)
        self.hide_button.clicked.connect(self.hide_requested)
        self.off_button.clicked.connect(self.quit_requested)
        self.header.moved.connect(self._remember_place)
        self.header.reset.connect(self._reset_place)
        self.input.textEdited.connect(self._typing)
        self.stop_button.clicked.connect(self._send_stop)
        self.new_chat_button.clicked.connect(self._new_chat)
        self.screen_button.clicked.connect(lambda: self._set_seeing(not self._sees))
        self.documents_button.clicked.connect(lambda: self._ask_documents(not self._with_documents))
        self.computer_button.clicked.connect(lambda: self._ask_about_computer(not self._with_computer))
        self.folder_button.clicked.connect(
            lambda: self._pick_project() if self._project else self._pick_folder())
        self.approve_button.clicked.connect(self._approve)
        self.reject_button.clicked.connect(lambda: self._send_intent(ApprovalIntent(False)))
        self.mic_button.pressed.connect(self._mic_pressed)
        self.mic_button.released.connect(self._mic_released)

    def _init_mic(self) -> None:
        if self._recorder is None:
            self._disable_mic()

    def _disable_mic(self, detail: str = "") -> None:
        reason = self._t("no_mic") + (f": {detail}" if detail else "")
        self.mic_button.setEnabled(False)
        self.mic_button.setToolTip(reason)
        self.conversation.add_line(reason, ERROR_COLOR)

    # ------------------------------------------------------------ position

    def _area(self) -> QRect | None:
        """The free part of the screen the window belongs to."""
        wanted = self._place.position
        screen = (QGuiApplication.screenAt(wanted) if wanted is not None else None) or QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen is not None else None

    def _move_to_place(self) -> None:
        """Where the user left it, or the top centre; always fully on a screen."""
        wanted, area = self._place.position, self._area()
        if area is None:
            return
        if wanted is None:
            wanted = QPoint(area.x() + (area.width() - self.width()) // 2, area.y() + TOP_MARGIN)
        self.move(keep_inside(wanted, self.size(), area))

    def _remember_place(self) -> None:
        self._place.save(self.pos())
        self._move_to_place()

    def _reset_place(self) -> None:
        self._place.save(None)
        self._move_to_place()

    # ------------------------------------------------------------ size

    def _start_stretching(self) -> None:
        self._stretch_from = self.geometry()
        self._needed_height(px(_CONVERSATION_MIN))  # an answer may have asked for more; it can scroll
        if QGuiApplication.platformName() == "wayland":
            self._settled.start()  # also after a click that changes nothing

    def _stretch(self, edges: Qt.Edge, by: QPoint) -> None:
        start = self._stretch_from
        screen = QGuiApplication.screenAt(start.center()) or self.screen()
        smallest = QSize(px(POPUP_WIDTH), self._needed_height(px(_CONVERSATION_MIN)))
        self.setGeometry(stretched(start, edges, by, smallest, screen.availableGeometry()))

    def _stop_stretching(self, edges: Qt.Edge) -> None:
        start, self._stretch_from = self._stretch_from, None
        self._settled.stop()
        if start is not None and self.size() != start.size():
            # What was not dragged may only be for now: a card made it taller, or the screen is small.
            chosen, sideways, down = self._place.size, edges & (_LEFT | _RIGHT), edges & _BOTTOM
            size = QSize(self.width(), self.height() - self._overhang)
            if not sideways and chosen is not None:
                size.setWidth(chosen.width())
            if not down:
                size.setHeight(chosen.height() if chosen is not None else self._height_without_cards())
            self._place.save_size(size)
            if QGuiApplication.platformName() != "wayland":  # which tells no position
                kept = self._place.position or self.pos()
                self._place.save(QPoint(self.x() if sideways else kept.x(), self.y() if down else kept.y()))
            self.size_action.setEnabled(True)
        self._fit_height()

    def _height_without_cards(self) -> int:
        """The height of the card once what is only shown for now has gone."""
        spacing = self._card.layout().spacing()
        passing = (self.permission, self.gauges, self.documents, self.preview)
        taken = sum(widget.height() + spacing for widget in passing if not widget.isHidden())
        return max(px(POPUP_HEIGHT), self.height() - self._overhang - taken)

    def _reset_size(self) -> None:
        self._place.save_size(None)
        self.size_action.setEnabled(False)
        self._fit_height()

    # ------------------------------------------------------------ text size

    @property
    def _minimum_height(self) -> int:
        return px(POPUP_HEIGHT) + self._overhang

    def _build_text_keys(self) -> None:
        """On the window, because the menu is built again with every specialty."""
        for keys, change in ((("Ctrl++", "Ctrl+="), self._larger_text), (("Ctrl+-",), self._smaller_text),
                             (("Ctrl+0",), self._usual_text)):
            for key in keys:
                QShortcut(QKeySequence(key), self, change)

    def _add_text_menu(self, menu: QMenu) -> None:
        self.text_menu = menu.addMenu("")
        self.text_actions = {}
        for name, key, change in (("text_larger", "Ctrl +", self._larger_text), ("text_smaller", "Ctrl -", self._smaller_text),
                                  ("text_usual", "Ctrl 0", self._usual_text)):
            # The key is only written here: a second shortcut with the same key would stop both.
            self.text_actions[name] = self.text_menu.addAction(f"{self._t(name)} \u2066({key})\u2069")
            self.text_actions[name].triggered.connect(change)
        self._show_text_size()

    def _show_text_size(self) -> None:
        percent = text_size()
        self.text_menu.setTitle(self._t("text_size", n=percent))
        self.text_actions["text_larger"].setEnabled(percent < self._largest_text(MAX_TEXT))
        self.text_actions["text_smaller"].setEnabled(percent > MIN_TEXT)
        self.text_actions["text_usual"].setEnabled(percent != USUAL_TEXT)

    def _larger_text(self) -> None:
        self._set_text_size(text_size() + TEXT_STEP)

    def _smaller_text(self) -> None:
        self._set_text_size(text_size() - TEXT_STEP)

    def _usual_text(self) -> None:
        self._set_text_size(USUAL_TEXT)

    def _largest_text(self, wanted: int) -> int:
        """``wanted`` percent, or less where a question with its buttons would not fit on the screen."""
        area = self._area()
        if area is not None:
            fits = min(100 * area.width() // POPUP_WIDTH, 100 * (area.height() - self._overhang) // _ASKING_HEIGHT)
            wanted = min(wanted, fits // TEXT_STEP * TEXT_STEP)
        return max(MIN_TEXT, wanted)

    def _set_text_size(self, percent: int) -> None:
        percent = self._largest_text(min(MAX_TEXT, percent))
        if percent == text_size():
            return
        self._place.save_text(percent)
        use_text_size(percent)
        with self.conversation.keeping_words():
            self.setMinimumSize(px(POPUP_WIDTH), self._minimum_height)
            self.setStyleSheet(stylesheet(percent))
            for layout in self.findChildren(QLayout):
                layout.invalidate()  # else they answer with the heights of the old text until later
            self.conversation.write_again()
            for panel in (self.screens, self.gauges, self.documents, self.sources):
                panel.fit_text()
            self._show_text_size()
            self._fit_height()
        self._place_companion()  # the header has another height, maybe in a window of the same size

    # ------------------------------------------------------------ public API

    @property
    def _about_screen(self) -> bool:
        """Questions go to the local models and concern the screen."""
        return self._agent is None and not (
            self._with_suhail or self._with_computer or self._with_documents or self._project or self._in_lesson)

    @property
    def mode(self) -> Mode:
        return "agent" if self.mode_button.isChecked() else "ask"

    def toggle(self) -> None:
        self._hidden_for_action = False  # an explicit user toggle supersedes it
        if self.isVisible():
            self.hide()
            return
        self._fit_height()
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()

    def hide_for_action(self) -> bool:
        """Hide the window while the agent acts so it takes no focus or click.

        Returns True if the popup was visible (and is now hidden). Adds nothing to the
        conversation; an active recording is still cancelled by ``hideEvent``.
        """
        if not self.isVisible():
            return False
        self._hidden_for_action = True
        self.hide()
        return True

    def restore_after_action(self) -> None:
        """Show the popup again without stealing focus, if ``hide_for_action`` hid it."""
        if not self._hidden_for_action:
            return
        self._hidden_for_action = False
        if self.isVisible():
            return
        self._fit_height()
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        try:
            self.show()
        finally:
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)

    def _fit_height(self) -> None:
        """Fit the conversation and the approval card, or keep the size the user chose.

        Never called between typing a question and capturing the screen: the area under the
        window is blanked in the capture, so another size would look like another screen.
        """
        if self._stretch_from is not None:
            return  # an edge is held; this runs again when it is let go
        chosen, area = self._place.size, self._area()
        if chosen is None:
            width, least = px(POPUP_WIDTH), px(_CONVERSATION_MIN)
            self.resize(width, self.height())  # the text is measured at the width it will have
            wanted = max(least, min(px(_CONVERSATION_MAX), self.conversation.content_height() + 8))
            height = self._height_on_screen(wanted, area)
            self.resize(width, height)
        else:
            size = QSize(chosen.width(), chosen.height() + self._overhang)
            if area is not None:
                size = size.boundedTo(area.size())
            self.resize(max(px(POPUP_WIDTH), size.width()), self.height())
            self.resize(self.width(), max(size.height(), self._height_on_screen(px(_CONVERSATION_MIN), area)))
        self._move_to_place()  # near the bottom edge, a taller window has to move up

    def _height_on_screen(self, conversation: int, area: QRect | None) -> int:
        """The same, but where the screen is too low the chat gives way first and then the preview."""
        self.preview.fit_text()
        height = self._needed_height(conversation)
        if area is None or height <= area.height():
            return height
        height = self._needed_height(max(px(_CONVERSATION_LEAST), conversation - height + area.height()))
        if height > area.height() and not self.preview.isHidden():
            self.preview.give_way(height - area.height())
            height = self._needed_height(px(_CONVERSATION_LEAST))
        return height

    def _needed_height(self, conversation: int) -> int:
        """The least height of the window that leaves ``conversation`` pixels to the chat."""
        self.conversation.setMinimumHeight(conversation)
        for widget in self._card.findChildren(QWidget):
            widget.ensurePolished()  # what was never shown does not have the font of the style yet
        # Layouts re-measure lazily (queued LayoutRequest) and parents cache child hints;
        # invalidate bottom-up so the size hint reflects a label just shown or hidden.
        for layout in (self.preview.layout(), self._card.layout(), self.layout()):
            layout.invalidate()
            layout.activate()
        return max(self._minimum_height, self.layout().sizeHint().height())

    def capture_exclusion(self) -> list[Rect]:
        """Screen rectangles the screen capture must blank out (the popup itself)."""
        if not self.isVisible():
            return []
        g = self.frameGeometry()
        if self.companion is None:
            return [Rect(g.x(), g.y(), g.width(), g.height())]
        # Not the empty strip next to the companion: the window below shows there.
        c = self.companion.geometry()
        top = self._overhang
        return [Rect(g.x(), g.y() + top, g.width(), g.height() - top),
                Rect(g.x() + c.x(), g.y() + max(0, c.y()), c.width(), top - max(0, c.y()))]

    # ------------------------------------------------------------ user input

    def _approve(self) -> None:
        box = self.preview.attach_box
        self._send_intent(ApprovalIntent(True, attach_screen=not box.isHidden() and box.isChecked()))

    def _typing(self, text: str) -> None:
        """On the first character, let the core look at the screen while the user types on."""
        if self.companion is not None:
            self.companion.mind.notice()
        started = bool(text) and not self._typed
        self._typed = bool(text)
        if started and self.mode == "ask" and self._about_screen:
            self._send_intent(PrepareIntent())

    def _submit_text(self) -> None:
        self._typed = False
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self._ask(text)

    def _ask(self, text: str) -> None:
        self._last_question = text
        if self._in_lesson:
            self._say_in_lesson(text)
            return
        self._offer = ()
        self.chips.offer(())
        self._looking = (self._agent is not None or self._about_screen) and not (self._agent is None and asks_for_web(text))
        self.conversation.add_line(text, USER_COLOR)
        self._send_intent(TextIntent(text, self.mode, self.agent, self._with_suhail, self._with_computer,
                                     self._with_documents, project=self._project))

    def _new_chat(self) -> None:
        # The view is cleared by ChatCleared, after a running answer has really stopped.
        self._send_intent(NewChatIntent())
        self.input.setFocus()

    def _send_stop(self) -> None:
        self._send_intent(StopIntent())

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_Escape:
            self._send_stop()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Up and self._last_question and not self.input.text():
            self.input.setText(self._last_question)  # to fix a misheard or mistyped question
            event.accept()
            return
        super().keyPressEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        if self._with_computer:
            self._send_intent(WatchComputerIntent(True))

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._with_computer:  # nobody is looking
            self._send_intent(WatchComputerIntent(False))
        self._cancel_recording()
        super().hideEvent(event)

    # ------------------------------------------------------------ microphone

    # Hotkey push-to-talk (HLD §5.1): the app drives the same recorder as the mic button.
    @property
    def is_listening(self) -> bool:
        return self._recording

    def start_listening(self) -> bool:
        self._mic_pressed()
        return self._recording

    def stop_listening(self) -> None:
        self._mic_released()

    def _mic_pressed(self) -> None:
        if self._recorder is None or self._recording:
            return
        try:
            self._recorder.start()
        except Exception as exc:  # noqa: BLE001 - any recorder failure means no mic
            log.warning("microphone unavailable: %s", exc)
            self._disable_mic(str(exc))
            return
        self._recording = True
        self._show_live(True)
        self._apply_state(AgentState.LISTENING)
        self._send_intent(PrepareIntent(voice=True, screen=self.mode == "ask" and self._about_screen))

    def _show_live(self, on: bool) -> None:
        self._restyle(self.mic_button, "live", on)
        self.mic_button.setIcon(icon("mic", INK if on else TEXT))

    def _mic_released(self) -> None:
        if self._recorder is None or not self._recording:
            return
        self._recording = False
        self._show_live(False)
        self._apply_state(self._state)
        try:
            wav = self._recorder.stop()
        except Exception as exc:  # noqa: BLE001
            log.warning("recorder stop failed: %s", exc)
            self.conversation.add_line(f"{self._t('recording_failed')}: {exc}", ERROR_COLOR)
            return
        if wav:
            self.chips.offer(())
            self._looking = self._agent is not None or self._about_screen
            self._offer = ("go_on", "again", "quiz", "end") if self._in_lesson else ()
            self._send_intent(AudioIntent(wav, self.mode, self.agent, self._with_suhail, self._with_computer,
                                          self._with_documents, self._in_lesson, self._project))

    def _cancel_recording(self) -> None:
        if self._recorder is None or not self._recording:
            return
        self._recording = False
        self._show_live(False)
        self._apply_state(self._state)
        try:
            self._recorder.cancel()
        except Exception:  # noqa: BLE001
            log.exception("recorder cancel failed")

    # ------------------------------------------------------------ events

    def _on_event(self, event: AgentEvent) -> None:
        match event:
            case StateChanged(state=state):
                self._state = state
                if state is AgentState.IDLE:
                    self.conversation.close_assistant()  # also after a stop, with all that arrived
                self._apply_state(state)
            case PhoneActivity(active=active):
                self._phone_active = active
                self._apply_state(self._state)
            case ChatCleared():
                self.conversation.clear_all()
                self._chunks_seen = False
                if self._in_lesson or self.chips.chips:
                    self._choose_agent(None)
                self.screens.hide()
                self.sources.put_away()
                self._fit_height()
            case ShareProposed():
                self._sharing = True
                self.preview.show_share(event)
                self._fit_height()
            case SuhailFeels(feeling=feeling):
                self._felt = True
                if self.companion is not None and feeling in _FEELING:
                    self.companion.play(_FEELING[feeling])
            case ComputerAlert(finding=finding):
                # No new height here: it could spoil a screen that is being prepared.
                self.conversation.add_line(f"{phrase(finding, self._t)}. {self._t(f'advice_{finding.kind}')}", WARN_COLOR)
                if self.companion is not None and self._state is AgentState.IDLE:
                    self.companion.mind.notice()
                    self.companion.play(Act.SAD)
            case LibraryChanged(documents=documents):
                self.documents.show_documents(documents)
                if self._reading_documents:
                    self._reading_documents = False
                    if documents:
                        self.conversation.add_line(self._t("documents_ready"), OK_COLOR)
                        if any(d.scans_left for d in documents):
                            self.conversation.add_line(self._t("documents_scanning"), MUTED_COLOR)
                        self._react(Act.HAPPY)
                if self._with_documents:
                    self._fit_height()
            case AnswerSources(sources=sources, links=links):
                self._show_sources(sources, links)
            case WebSetupNeeded(request=request):
                self.sources.show_setup(request)
                self._fit_height()
            case WebStep():
                self._show_web_step(event)
            case SourcesFound(sources=found):
                if found:
                    self.sources.show_sources(found)
                else:
                    self.conversation.add_line(self._t("web_nothing"), WARN_COLOR)
                self._fit_height()
            case SourcesAdded():
                self._show_added(event)
            case ProjectOpened():
                self._enter_project(event)
            case ProjectStep():
                self._show_step(event)
            case ProjectSources():
                self._show_places(event)
            case SystemReading(status=status):
                self._show_reading(status)
            case AgentStatus(text=text):
                self.conversation.add_line(f"… {text}", MUTED_COLOR)
            case NotesForgotten(count=count):
                self.conversation.add_line(self._t("forgot", n=count), MUTED_COLOR)
            case WorkProgress(what=what, done=done, total=total):
                if what:
                    self.status_label.setText(self._t(what, done=done + 1, total=total))
                self.activity.show_share(done / total if what and total else None)
            case ToolFinished(result=result):
                self._result = result
                self._offer = ("copy",)
            case LectureReady():
                self._offer = ("teach", "quiz", "copy")
            case ScamChecked(level=level):
                self._felt = True
                self._pending_act = {"scam": Act.SAD, "careful": Act.TILT}.get(level, Act.HAPPY)
            case ScreenContext(current=current, earlier=earlier, notes=notes):
                self.gauges.hide()
                self.screens.show_screens(current, earlier, notes)
            case TranscriptReady(text=text):
                self._last_question = text
                self.conversation.add_line(f"🎤 {text}", USER_COLOR)
            case AnswerChunk(text=text):
                self._chunks_seen = True
                self.conversation.append_assistant(text)
                if self.companion is not None:
                    self.companion.mind.say()
                self._fit_height()
            case AnswerDone(text=text):
                if not self._chunks_seen and text:
                    self.conversation.add_answer(text)
                self._chunks_seen = False
                self.conversation.close_assistant()
                if not self._felt:  # Suhail already showed how he feels about it
                    self._react(Act.HAPPY)
                self._felt = False
                self._fit_height()
            case ActionProposed(step=step, decision=decision, reason=reason, preview_png=png, target=target):
                self.preview.show_proposal(step, decision, reason, png, target)
                self._fit_height()
            case ActionExecuted(step=step, ok=ok, detail=detail):
                desc = describe_action(step)
                if ok:
                    self.conversation.add_line(f"✓ {desc}", OK_COLOR)
                else:
                    suffix = f" {detail}" if detail else ""
                    self.conversation.add_line(f"✗ {desc}{suffix}", ERROR_COLOR)
            case TaskFinished(reason=reason, summary=summary):
                color = MUTED_COLOR if reason == "done" else WARN_COLOR
                if summary and summary != self._told:
                    self.conversation.add_line(one_language(summary, self._language, self._address, self._voice), color)
                self._told = ""
                self.preview.hide()
                self._fit_height()
            case ErrorEvent(kind=kind, message=message):
                self._react(Act.SAD)
                self._told = message
                self.conversation.add_line(error_words(kind, message, self._language, self._address, self._voice), ERROR_COLOR)
                self._fit_height()

    def _apply_state(self, state: AgentState) -> None:
        self.sources.set_busy(state is not AgentState.IDLE or self._phone_active)
        color = _STATE_COLOR[state]
        color = accent() if color == _ACCENT else color
        words = "thinking_quietly" if state is AgentState.THINKING and not (
            self._looking and self._sees) else state.value
        for_phone = self._phone_active and state is AgentState.IDLE
        self.status_label.setText(self._t("phone_active" if for_phone else words))
        self.status_label.setStyleSheet(f"color: {color or TEXT};")
        self.activity.show_activity(color)
        self._card.set_light(color)
        if self.companion is not None:
            self.companion.set_mood(_MOOD[state], color)
            listening = state is AgentState.LISTENING
            (self._level_timer.start if listening else self._level_timer.stop)()
            if self._pending_act is not None and state is AgentState.IDLE:
                self.companion.play(self._pending_act)
            self._pending_act = None
        if state is AgentState.IDLE:
            self.activity.show_share(None)
            self._offer_next()
        busy = for_phone or state not in (AgentState.IDLE, AgentState.LISTENING)
        self.send_button.setVisible(not busy)
        self.stop_button.setVisible(busy)
        self.preview.set_approval_enabled(state is AgentState.AWAITING_APPROVAL)
        if self._sharing and state is not AgentState.AWAITING_APPROVAL:
            self._sharing = False
            self.preview.hide()
            self._fit_height()

    def _react(self, act: Act) -> None:
        """Show how it went once the work is over (the end of a mood would cut it short)."""
        self._pending_act = act

    def eventFilter(self, watched, event: QEvent) -> bool:  # noqa: N802 - Qt override
        if watched is self.input and event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self._restyle(self.composer, "active", event.type() == QEvent.Type.FocusIn)
        return super().eventFilter(watched, event)

    @staticmethod
    def _restyle(widget: QWidget, name: str, on: bool) -> None:
        """Set a property the stylesheet looks at; Qt only re-reads it when told to."""
        widget.setProperty(name, "true" if on else "false")
        widget.style().unpolish(widget)
        widget.style().polish(widget)

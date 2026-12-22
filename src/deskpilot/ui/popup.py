"""The DeskPilot popup (HLD §4.1).

Receives ``AgentEvent`` objects from the event bus and sends ``UserIntent`` objects through
the ``send_intent`` callback. The bus listener may be called from any thread, so it only
emits a Qt signal; widgets are touched exclusively in ``_on_event`` on the GUI thread.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Protocol

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QActionGroup, QGuiApplication, QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from deskpilot.events import (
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
    StateChanged,
    StopIntent,
    TaskFinished,
    TextIntent,
    TranscriptReady,
    UserIntent,
)
from deskpilot.platform.base import Rect
from deskpilot.ui.widgets import ActionPreview, ConversationView, describe_action
from deskpilot.ui.widgets.conversation import (
    ERROR_COLOR,
    MUTED_COLOR,
    OK_COLOR,
    USER_COLOR,
    WARN_COLOR,
)

log = logging.getLogger(__name__)

POPUP_WIDTH = 520
_LOCAL_LABEL = "Local / محلي"
POPUP_HEIGHT = 420
TOP_MARGIN = 40

_STATE_TEXT: dict[AgentState, tuple[str, str]] = {
    AgentState.IDLE: ("Idle / جاهز", "#9aa0a6"),
    AgentState.LISTENING: ("Listening / يستمع", "#81c995"),
    AgentState.THINKING: ("Thinking / يفكر", "#8ab4f8"),
    AgentState.ANSWERING: ("Answering / يجيب", "#c58af9"),
    AgentState.PROPOSING: ("Proposing / يقترح", "#fdd663"),
    AgentState.AWAITING_APPROVAL: ("Awaiting approval / بانتظار الموافقة", "#ffb74d"),
    AgentState.ACTING: ("Acting / ينفذ", "#f28b82"),
    AgentState.VERIFYING: ("Verifying / يتحقق", "#78d9ec"),
}

_STYLE = """
QFrame#card { background: #202124; border: 1px solid #3c4043; border-radius: 14px; }
QLabel { color: #e8eaed; }
QTextBrowser, QLineEdit {
    background: #292a2d; color: #e8eaed; border: 1px solid #3c4043;
    border-radius: 8px; padding: 6px; selection-background-color: #3b5a8c;
}
QPushButton {
    background: #35363a; color: #e8eaed; border: 1px solid #4a4c50;
    border-radius: 8px; padding: 5px 12px;
}
QPushButton:hover:enabled { background: #404246; }
QPushButton:disabled { color: #6f7378; background: #2a2b2e; }
QPushButton:checked { background: #3b5a8c; border-color: #8ab4f8; }
QCheckBox { color: #e8eaed; }
QPushButton#approve:enabled { background: #1e6b3a; border-color: #81c995; }
QPushButton#reject:enabled { background: #7a2b2b; border-color: #f28b82; }
QPushButton#stop { color: #f28b82; }
QMenu { background: #292a2d; color: #e8eaed; border: 1px solid #4a4c50; }
QMenu::item:selected { background: #3b5a8c; }
QLabel#screen { color: #9aa0a6; font-size: 11px; }
QFrame#preview { background: #2b2c30; border: 1px solid #4a4c50; border-radius: 8px; }
QLabel#previewAction { color: #fdd663; font-family: monospace; }
QLabel#previewDecision { color: #9aa0a6; }
"""


class RecorderLike(Protocol):
    """Push-to-talk microphone. ``start`` may raise if the mic is unavailable."""

    def start(self) -> None: ...

    def stop(self) -> bytes: ...

    def cancel(self) -> None: ...


class Popup(QWidget):
    _event_received = Signal(object)

    def __init__(
        self,
        bus: EventBus,
        send_intent: Callable[[UserIntent], None],
        recorder: RecorderLike | None = None,
        parent: QWidget | None = None,
        agents: Sequence[AgentTarget] = (),
    ) -> None:
        super().__init__(parent)
        self._send_intent = send_intent
        self._agent: AgentTarget | None = None
        self._folder = ""
        self._sharing = False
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
        self.setFixedWidth(POPUP_WIDTH)
        self.setMinimumHeight(POPUP_HEIGHT)
        self._hidden_for_action = False
        self.setStyleSheet(_STYLE)

        self._build_ui(agents)
        self._wire_signals()
        self._init_mic()
        self._apply_state(AgentState.IDLE)
        self._place_top_center()

        # The bus may call us from a worker thread: only emit; the connection is queued
        # automatically when emitted from another thread.
        self._event_received.connect(self._on_event)
        unsubscribe = bus.subscribe(self._event_received.emit)
        self.destroyed.connect(lambda *_: unsubscribe())

    # ------------------------------------------------------------ construction

    def _build_ui(self, agents: Sequence[AgentTarget]) -> None:
        card = QFrame(self)
        card.setObjectName("card")
        self._card = card
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        # Height is managed by ``_fit_height``; don't let the layout pin a stale minimum.
        outer.setSizeConstraint(QVBoxLayout.SizeConstraint.SetNoConstraint)
        outer.addWidget(card)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        self.status_label = QLabel()
        self.stop_button = QPushButton("■ Stop")
        self.stop_button.setObjectName("stop")
        self.new_chat_button = QPushButton("＋ New chat")
        self.new_chat_button.setToolTip(
            "محادثة جديدة، مع بقاء ملاحظات النوافذ / Start over; notes about windows are kept")
        self.memory_button = QPushButton("Memory")
        self.memory_button.setToolTip("ما يتذكره عن النوافذ / What is remembered about windows")
        self.memory_button.setMenu(self._build_memory_menu())
        status_row = QHBoxLayout()
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.memory_button)
        status_row.addWidget(self.new_chat_button)
        status_row.addWidget(self.stop_button)
        layout.addLayout(status_row)

        self.screen_label = QLabel()
        self.screen_label.setObjectName("screen")
        self.screen_label.setTextFormat(Qt.TextFormat.PlainText)  # titles are untrusted
        self.screen_label.hide()
        layout.addWidget(self.screen_label)

        self.conversation = ConversationView()
        layout.addWidget(self.conversation, 1)

        self.preview = ActionPreview()
        self.approve_button = self.preview.approve_button
        self.reject_button = self.preview.reject_button
        layout.addWidget(self.preview)

        self.input = QLineEdit()
        self.input.setPlaceholderText("اسأل عن شاشتك… / Ask about your screen…")
        self.mode_button = QPushButton("Agent")
        self.mode_button.setCheckable(True)
        self.mode_button.setToolTip("Unchecked: ask about the screen. Checked: agent may act.")
        self.mic_button = QPushButton("🎤")
        self.mic_button.setToolTip("Hold to talk")
        input_row = QHBoxLayout()
        input_row.addWidget(self.input, 1)
        input_row.addWidget(self.mode_button)
        input_row.addWidget(self.mic_button)
        layout.addLayout(input_row)

        self.agent_button = QPushButton(_LOCAL_LABEL)
        self.agent_button.setToolTip("من يجيب / Who answers")
        self.agent_button.setMenu(self._build_agent_menu(agents))
        self.folder_button = QPushButton()
        self.folder_button.setToolTip("المجلد الذي يمكنه قراءته / The folder it may read")
        self.edits_box = QCheckBox("May edit / يعدّل الملفات")
        agent_row = QHBoxLayout()
        agent_row.addWidget(self.agent_button)
        agent_row.addWidget(self.folder_button)
        agent_row.addWidget(self.edits_box)
        agent_row.addStretch(1)
        layout.addLayout(agent_row)
        self.agent_button.setVisible(bool(agents))
        self._choose_agent(None)

    def _build_agent_menu(self, agents: Sequence[AgentTarget]) -> QMenu:
        menu = QMenu(self)
        group = QActionGroup(menu)
        self.agent_actions = {}
        for target in (None, *agents):
            action = menu.addAction(target.label if target is not None else _LOCAL_LABEL)
            action.setCheckable(True)
            action.setChecked(target is None)
            action.triggered.connect(lambda _checked, chosen=target: self._choose_agent(chosen))
            group.addAction(action)
            self.agent_actions[action.text()] = action
        return menu

    def _choose_agent(self, target: AgentTarget | None) -> None:
        """Who answers from now on. The local models are the only ones that keep it all here."""
        self._agent = target
        outside = target is not None
        self.agent_button.setText(target.label if target is not None else _LOCAL_LABEL)
        if outside:
            self.mode_button.setChecked(False)  # desktop control stays local
        self.mode_button.setEnabled(not outside)
        self.folder_button.setVisible(outside)
        self._set_folder(self._folder)

    def _set_folder(self, folder: str) -> None:
        self._folder = folder
        name = folder.rstrip("/").rsplit("/", 1)[-1]
        self.folder_button.setText(f"📁 {name[:24]}" if folder else "📁 No folder / بلا مجلد")
        self.edits_box.setVisible(self._agent is not None and bool(folder))
        if not folder:
            self.edits_box.setChecked(False)

    def _pick_folder(self) -> None:
        """Choose a folder; cancelling the dialog goes back to none."""
        self._set_folder(QFileDialog.getExistingDirectory(self, "Folder the agent may read", self._folder))

    @property
    def agent(self) -> AgentTarget | None:
        """The chosen outside agent with its current permissions."""
        if self._agent is None:
            return None
        return AgentTarget(self._agent.kind, self._agent.model, self._folder, self.edits_box.isChecked())

    def _build_memory_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.addAction("انسَ هذه النافذة / Forget this window").triggered.connect(
            lambda: self._send_intent(ForgetIntent("window")))
        menu.addAction("انسَ كل شيء / Forget everything").triggered.connect(
            lambda: self._send_intent(ForgetIntent("all")))
        menu.addSeparator()
        self.pause_memory_action = menu.addAction("إيقاف التذكر مؤقتاً / Pause memory")
        self.pause_memory_action.setCheckable(True)
        self.pause_memory_action.toggled.connect(self._pause_memory)
        return menu

    def _pause_memory(self, paused: bool) -> None:
        self.memory_button.setText("Memory off" if paused else "Memory")
        self._send_intent(PauseMemoryIntent(paused))

    def _wire_signals(self) -> None:
        self.input.returnPressed.connect(self._submit_text)
        self.input.textEdited.connect(self._typing)
        self.stop_button.clicked.connect(self._send_stop)
        self.new_chat_button.clicked.connect(self._new_chat)
        self.folder_button.clicked.connect(self._pick_folder)
        self.approve_button.clicked.connect(self._approve)
        self.reject_button.clicked.connect(lambda: self._send_intent(ApprovalIntent(False)))
        self.mic_button.pressed.connect(self._mic_pressed)
        self.mic_button.released.connect(self._mic_released)

    def _init_mic(self) -> None:
        if self._recorder is None:
            self._disable_mic("Microphone unavailable")

    def _disable_mic(self, reason: str) -> None:
        self.mic_button.setEnabled(False)
        self.mic_button.setToolTip(reason)
        self.conversation.add_line(f"⚠ {reason} / الميكروفون غير متاح", ERROR_COLOR)

    def _place_top_center(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        self.move(area.x() + (area.width() - self.width()) // 2, area.y() + TOP_MARGIN)

    # ------------------------------------------------------------ public API

    @property
    def mode(self) -> Mode:
        return "agent" if self.mode_button.isChecked() else "ask"

    def toggle(self) -> None:
        self._hidden_for_action = False  # an explicit user toggle supersedes it
        if self.isVisible():
            self.hide()
            return
        self._place_top_center()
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
        self._place_top_center()
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        try:
            self.show()
        finally:
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)

    def _fit_height(self) -> None:
        """Grow to fit the preview (or shrink back to the minimum when it hides)."""
        # Layouts re-measure lazily (queued LayoutRequest) and parents cache child hints;
        # invalidate bottom-up so the size hint reflects a label just shown or hidden.
        for layout in (self.preview.layout(), self._card.layout(), self.layout()):
            layout.invalidate()
            layout.activate()
        self.resize(POPUP_WIDTH, max(POPUP_HEIGHT, self.layout().sizeHint().height()))

    def capture_exclusion(self) -> list[Rect]:
        """Screen rectangles the screen capture must blank out (the popup itself)."""
        if not self.isVisible():
            return []
        g = self.frameGeometry()
        return [Rect(g.x(), g.y(), g.width(), g.height())]

    # ------------------------------------------------------------ user input

    def _approve(self) -> None:
        box = self.preview.attach_box
        self._send_intent(ApprovalIntent(True, attach_screen=not box.isHidden() and box.isChecked()))

    def _typing(self, text: str) -> None:
        """On the first character, let the core look at the screen while the user types on."""
        started = bool(text) and not self._typed
        self._typed = bool(text)
        if started and self.mode == "ask" and self._agent is None:
            self._send_intent(PrepareIntent())

    def _submit_text(self) -> None:
        self._typed = False
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self._last_question = text
        self.conversation.add_line(text, USER_COLOR)
        self._send_intent(TextIntent(text, self.mode, self.agent))

    def _new_chat(self) -> None:
        # The view is cleared by ChatCleared, after a running answer has really stopped.
        self._send_intent(NewChatIntent())
        self.input.setFocus()

    def _show_screens(self, current: str, earlier: tuple[str, ...], notes: int) -> None:
        """Say which screens the answer can use, so a mix-up is visible to the user."""
        lines = [f"🖥 {current}"] + ([f"↩ {' · '.join(earlier)}"] if earlier else [])
        if notes:
            lines.append(f"🗒 {notes} note{'s' if notes > 1 else ''} from earlier chats / ملاحظات سابقة")
        metrics = self.screen_label.fontMetrics()
        width = POPUP_WIDTH - 40
        self.screen_label.setText(
            "\n".join(metrics.elidedText(line, Qt.TextElideMode.ElideRight, width) for line in lines))
        self.screen_label.show()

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

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._cancel_recording()
        super().hideEvent(event)

    # ------------------------------------------------------------ microphone

    # Hotkey push-to-talk (HLD §5.1): the app drives the same recorder as the mic button.
    @property
    def is_listening(self) -> bool:
        return self._recording

    def start_listening(self) -> bool:
        self._mic_pressed()
        if self._recording:
            self._apply_state(AgentState.LISTENING)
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
            self._disable_mic(f"Microphone unavailable: {exc}")
            return
        self._recording = True
        self._send_intent(PrepareIntent(voice=True, screen=self.mode == "ask" and self._agent is None))

    def _mic_released(self) -> None:
        if self._recorder is None or not self._recording:
            return
        self._recording = False
        try:
            wav = self._recorder.stop()
        except Exception as exc:  # noqa: BLE001
            log.warning("recorder stop failed: %s", exc)
            self.conversation.add_line(f"⚠ Recording failed: {exc}", ERROR_COLOR)
            return
        if wav:
            self._send_intent(AudioIntent(wav, self.mode, self.agent))

    def _cancel_recording(self) -> None:
        if self._recorder is None or not self._recording:
            return
        self._recording = False
        try:
            self._recorder.cancel()
        except Exception:  # noqa: BLE001
            log.exception("recorder cancel failed")

    # ------------------------------------------------------------ events

    def _on_event(self, event: AgentEvent) -> None:
        match event:
            case StateChanged(state=state):
                self._apply_state(state)
            case ChatCleared():
                self.conversation.clear_all()
                self._chunks_seen = False
                self.screen_label.hide()
            case ShareProposed(target=target, items=items, can_attach_screen=can, attach_screen=attach):
                self._sharing = True
                self.preview.show_share(target, items, can, attach)
                self._fit_height()
            case AgentStatus(text=text):
                self.conversation.add_line(f"… {text}", MUTED_COLOR)
            case NotesForgotten(count=count):
                self.conversation.add_line(f"🗒 Forgot {count} / تم نسيان {count}", MUTED_COLOR)
            case ScreenContext(current=current, earlier=earlier, notes=notes):
                self._show_screens(current, earlier, notes)
            case TranscriptReady(text=text):
                self._last_question = text
                self.conversation.add_line(f"🎤 {text}", USER_COLOR)
            case AnswerChunk(text=text):
                self._chunks_seen = True
                self.conversation.append_assistant(text)
            case AnswerDone(text=text):
                if not self._chunks_seen and text:
                    self.conversation.add_line(text)
                self._chunks_seen = False
                self.conversation.close_assistant()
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
                line = f"■ {reason}: {summary}" if summary else f"■ {reason}"
                self.conversation.add_line(line, color)
                self.preview.hide()
                self._fit_height()
            case ErrorEvent(kind=kind, message=message):
                self.conversation.add_line(f"⚠ {kind}: {message}", ERROR_COLOR)

    def _apply_state(self, state: AgentState) -> None:
        text, color = _STATE_TEXT[state]
        self.status_label.setText(f"● {text}")
        self.status_label.setStyleSheet(f"color: {color}; font-weight: 600;")
        self.preview.set_approval_enabled(state is AgentState.AWAITING_APPROVAL)
        if self._sharing and state is not AgentState.AWAITING_APPROVAL:
            self._sharing = False
            self.preview.hide()
            self._fit_height()

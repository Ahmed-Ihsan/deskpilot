from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from deskpilot.core.schemas import Action, Step
from deskpilot.events import (
    ActionExecuted,
    ActionProposed,
    AgentState,
    AnswerChunk,
    AnswerDone,
    ApprovalIntent,
    AudioIntent,
    Decision,
    ErrorEvent,
    PrepareIntent,
    EventBus,
    StateChanged,
    StopIntent,
    TaskFinished,
    TextIntent,
    TranscriptReady,
)
from deskpilot.platform.base import Rect
from deskpilot.ui.popup import Popup
from deskpilot.ui.widgets import describe_action, is_rtl_text

_app = QApplication.instance() or QApplication([])


class FakeRecorder:
    def __init__(self, wav: bytes = b"RIFFwav", fail_start: bool = False) -> None:
        self.wav = wav
        self.fail_start = fail_start
        self.calls: list[str] = []

    def start(self) -> None:
        self.calls.append("start")
        if self.fail_start:
            raise RuntimeError("no mic")

    def stop(self) -> bytes:
        self.calls.append("stop")
        return self.wav

    def cancel(self) -> None:
        self.calls.append("cancel")


class Harness:
    def __init__(self, recorder: FakeRecorder | None = None) -> None:
        self.bus = EventBus()
        self.sent: list = []
        self.popup = Popup(self.bus, self.sent.append, recorder)

    def publish(self, *events) -> None:
        for event in events:
            self.bus.publish(event)
        QApplication.processEvents()

    def text(self) -> str:
        return self.popup.conversation.toPlainText()


@pytest.fixture
def h():
    harness = Harness(FakeRecorder())
    yield harness
    harness.popup.close()
    harness.popup.deleteLater()


def make_step(**action) -> Step:
    return Step(thought="because", action=Action(**action))


def type_and_enter(popup: Popup, text: str) -> None:
    popup.input.setText(text)
    QTest.keyClick(popup.input, Qt.Key.Key_Return)


def make_png(width: int = 600, height: int = 400) -> bytes:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("red"))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buf, "PNG")
    buf.close()
    return bytes(data)


def propose(h, png: bytes | None, **action) -> None:
    action = action or {"type": "click", "x": 10, "y": 20}
    h.publish(ActionProposed(make_step(**action), Decision.CONFIRM, "", preview_png=png))


# ---------------------------------------------------------------- input

def test_enter_sends_ask_text_and_clears(h):
    type_and_enter(h.popup, "ما هذا الخطأ؟")
    assert h.sent == [TextIntent("ما هذا الخطأ؟", "ask")]
    assert h.popup.input.text() == ""
    assert "ما هذا الخطأ؟" in h.text()


def test_enter_sends_agent_mode_when_toggled(h):
    h.popup.mode_button.click()
    type_and_enter(h.popup, "open firefox")
    assert h.sent == [TextIntent("open firefox", "agent")]


def test_empty_text_ignored(h):
    type_and_enter(h.popup, "   ")
    assert h.sent == []


def test_escape_sends_stop_from_any_child(h):
    h.popup.show()
    for widget in (h.popup.input, h.popup.conversation, h.popup):
        h.sent.clear()
        QTest.keyClick(widget, Qt.Key.Key_Escape)
        assert h.sent == [StopIntent()], widget


def test_stop_button_sends_stop(h):
    h.popup.stop_button.click()
    assert h.sent == [StopIntent()]


# ---------------------------------------------------------------- approval

def test_approval_buttons_follow_state(h):
    assert not h.popup.approve_button.isEnabled()
    assert not h.popup.reject_button.isEnabled()
    h.publish(StateChanged(AgentState.AWAITING_APPROVAL))
    assert h.popup.approve_button.isEnabled()
    assert h.popup.reject_button.isEnabled()
    h.publish(StateChanged(AgentState.ACTING))
    assert not h.popup.approve_button.isEnabled()


def test_approve_and_reject_send_intents(h):
    h.publish(StateChanged(AgentState.AWAITING_APPROVAL))
    h.popup.approve_button.click()
    h.popup.reject_button.click()
    assert h.sent == [ApprovalIntent(True), ApprovalIntent(False)]


def test_status_label_shows_state(h):
    h.publish(StateChanged(AgentState.LISTENING))
    assert "Listening" in h.popup.status_label.text()
    assert "يستمع" in h.popup.status_label.text()


# ---------------------------------------------------------------- events

def test_chunks_then_done_shows_text_once(h):
    h.publish(AnswerChunk("Hello "), AnswerChunk("world"), AnswerDone("Hello world"))
    assert h.text().count("Hello world") == 1
    assert len(h.text().strip().splitlines()) == 1


def test_done_without_chunks_shows_full_text(h):
    h.publish(AnswerDone("Full answer"))
    assert h.text().count("Full answer") == 1


def test_second_answer_starts_new_message(h):
    h.publish(AnswerChunk("one"), AnswerDone("one"), AnswerChunk("two"), AnswerDone("two"))
    assert h.text().strip().splitlines() == ["one", "two"]


def test_transcript_shown(h):
    h.publish(TranscriptReady("ماذا يعني هذا"))
    assert "🎤 ماذا يعني هذا" in h.text()


def test_action_proposed_shows_preview(h):
    assert h.popup.preview.isHidden()
    step = make_step(type="click", x=10, y=20)
    h.publish(ActionProposed(step, Decision.CONFIRM, "needs approval"))
    assert not h.popup.preview.isHidden()
    assert h.popup.preview.thought_label.text() == "because"
    assert h.popup.preview.action_label.text() == "click (10, 20)"
    assert "needs approval" in h.popup.preview.decision_label.text()


def test_action_executed_lines(h):
    step = make_step(type="key", keys="ctrl+l")
    h.publish(ActionExecuted(step, True), ActionExecuted(step, False, "boom"))
    lines = h.text().strip().splitlines()
    assert lines == ["✓ key ctrl+l", "✗ key ctrl+l boom"]


def test_task_finished_hides_preview_and_summarises(h):
    step = make_step(type="click", x=1, y=2)
    h.publish(ActionProposed(step, Decision.AUTO, ""))
    h.publish(TaskFinished("done", "All good"))
    assert h.popup.preview.isHidden()
    assert "All good" in h.text()


def test_error_event_shown(h):
    h.publish(ErrorEvent("ollama_down", "cannot connect"))
    assert "cannot connect" in h.text()


def test_html_in_model_text_is_escaped(h):
    h.publish(
        AnswerChunk("<b>x</b>"),
        AnswerDone("<b>x</b>"),
        ErrorEvent("other", "<i>y</i>"),
        TranscriptReady("<u>z</u>"),
    )
    plain = h.text()
    assert "<b>x</b>" in plain and "<i>y</i>" in plain and "<u>z</u>" in plain
    assert "<b>" not in h.popup.conversation.toHtml().replace("&lt;b&gt;", "")


def test_event_from_worker_thread_is_queued(h):
    import threading

    t = threading.Thread(target=h.bus.publish, args=(AnswerDone("from thread"),))
    t.start()
    t.join()
    QApplication.processEvents()
    assert "from thread" in h.text()


# ---------------------------------------------------------------- mic

def test_mic_push_to_talk_sends_audio(h):
    rec = h.popup._recorder
    QTest.mousePress(h.popup.mic_button, Qt.MouseButton.LeftButton)
    assert rec.calls == ["start"]
    QTest.mouseRelease(h.popup.mic_button, Qt.MouseButton.LeftButton)
    assert rec.calls == ["start", "stop"]
    assert h.sent == [PrepareIntent(voice=True), AudioIntent(b"RIFFwav", "ask")]


def test_mic_uses_agent_mode(h):
    h.popup.mode_button.click()
    h.popup.mic_button.pressed.emit()
    h.popup.mic_button.released.emit()
    assert h.sent == [PrepareIntent(voice=True, screen=False), AudioIntent(b"RIFFwav", "agent")]


def test_mic_empty_wav_not_sent():
    harness = Harness(FakeRecorder(wav=b""))
    harness.popup.mic_button.pressed.emit()
    harness.popup.mic_button.released.emit()
    assert harness.sent == [PrepareIntent(voice=True)]


def test_mic_start_failure_disables_button():
    harness = Harness(FakeRecorder(fail_start=True))
    harness.popup.mic_button.pressed.emit()
    harness.popup.mic_button.released.emit()
    assert not harness.popup.mic_button.isEnabled()
    assert harness.popup.mic_button.toolTip()
    assert "no mic" in harness.text()
    assert harness.sent == []
    assert harness.popup._recorder.calls == ["start"]


def test_no_recorder_disables_mic():
    harness = Harness(None)
    assert not harness.popup.mic_button.isEnabled()
    assert harness.popup.mic_button.toolTip()
    assert harness.text().strip()


def test_hiding_cancels_recording(h):
    h.popup.show()
    h.popup.mic_button.pressed.emit()
    h.popup.hide()
    assert h.popup._recorder.calls == ["start", "cancel"]
    h.popup.mic_button.released.emit()
    assert h.sent == [PrepareIntent(voice=True)]


# ---------------------------------------------------------------- window

def test_capture_exclusion_and_toggle(h):
    assert h.popup.capture_exclusion() == []
    h.popup.toggle()
    assert h.popup.isVisible()
    rects = h.popup.capture_exclusion()
    assert len(rects) == 1
    g = h.popup.frameGeometry()
    assert rects[0] == Rect(g.x(), g.y(), g.width(), g.height())
    h.popup.toggle()
    assert not h.popup.isVisible()
    assert h.popup.capture_exclusion() == []


def test_window_geometry_and_flags(h):
    assert h.popup.width() == 520
    flags = h.popup.windowFlags()
    assert flags & Qt.WindowType.WindowStaysOnTopHint
    assert flags & Qt.WindowType.FramelessWindowHint
    assert flags & Qt.WindowType.Tool
    area = QGuiApplication.primaryScreen().availableGeometry()
    assert h.popup.pos().y() == area.y() + 40
    assert h.popup.pos().x() == area.x() + (area.width() - 520) // 2


# ---------------------------------------------------------------- preview image

def test_preview_image_shown_and_scaled_for_valid_png(h):
    propose(h, make_png(600, 400))
    label = h.popup.preview.preview_image
    assert not label.isHidden()
    pm = label.pixmap()
    assert not pm.isNull()
    assert pm.width() <= 320 and pm.height() <= 200
    assert abs(pm.width() / pm.height() - 1.5) < 0.05  # aspect ratio kept


def test_preview_image_hidden_without_png(h):
    propose(h, None)
    assert h.popup.preview.preview_image.isHidden()
    assert not h.popup.preview.isHidden()


def test_preview_image_hidden_for_corrupt_png(h):
    propose(h, make_png())
    assert not h.popup.preview.preview_image.isHidden()
    propose(h, b"\x89PNG not really a png")
    assert h.popup.preview.preview_image.isHidden()


def test_preview_image_cleared_by_next_proposal_without_png(h):
    propose(h, make_png())
    propose(h, None)
    assert h.popup.preview.preview_image.isHidden()


def test_popup_height_grows_with_preview_and_shrinks_back(h):
    h.popup.show()
    propose(h, None)
    base = h.popup.height()
    propose(h, make_png())
    assert h.popup.height() > base
    assert h.popup.width() == 520
    propose(h, None)
    assert h.popup.height() == base
    propose(h, make_png())
    h.publish(TaskFinished("done", ""))
    assert 420 <= h.popup.height() <= base


def test_height_growth_keeps_top_center_placement(h):
    h.popup.show()
    propose(h, make_png())
    area = QGuiApplication.primaryScreen().availableGeometry()
    assert h.popup.pos().y() == area.y() + 40
    assert h.popup.pos().x() == area.x() + (area.width() - 520) // 2


# ---------------------------------------------------------------- hide for action

def test_hide_for_action_hides_and_restore_shows_without_activating(h):
    h.popup.show()
    assert h.popup.hide_for_action() is True
    assert not h.popup.isVisible()
    h.popup.restore_after_action()
    assert h.popup.isVisible()
    assert not h.popup.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)


def test_restore_sets_show_without_activating_during_show(h):
    seen: list[bool] = []
    original_show = h.popup.show

    def spy_show() -> None:
        seen.append(h.popup.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        original_show()

    h.popup.show()
    h.popup.hide_for_action()
    h.popup.show = spy_show
    h.popup.restore_after_action()
    assert seen == [True]


def test_hide_for_action_when_hidden_returns_false_and_stays_hidden(h):
    assert h.popup.hide_for_action() is False
    h.popup.restore_after_action()
    assert not h.popup.isVisible()


def test_restore_twice_is_harmless(h):
    h.popup.show()
    h.popup.hide_for_action()
    h.popup.restore_after_action()
    h.popup.restore_after_action()
    assert h.popup.isVisible()


def test_hide_for_action_adds_no_conversation_message(h):
    h.popup.show()
    before = h.text()
    h.popup.hide_for_action()
    h.popup.restore_after_action()
    assert h.text() == before


def test_hide_for_action_still_cancels_recording(h):
    h.popup.show()
    h.popup.mic_button.pressed.emit()
    h.popup.hide_for_action()
    assert h.popup._recorder.calls == ["start", "cancel"]


def test_user_toggle_after_hide_for_action_wins(h):
    h.popup.show()
    h.popup.hide_for_action()
    h.popup.toggle()
    assert h.popup.isVisible()
    h.popup.toggle()
    assert not h.popup.isVisible()
    h.popup.restore_after_action()  # stale restore must not resurrect it
    assert not h.popup.isVisible()


# ---------------------------------------------------------------- helpers

def test_describe_action_variants():
    assert describe_action(make_step(type="type", text="hi")) == 'type "hi"'
    assert describe_action(make_step(type="type", text="hi", x=5, y=7)) == 'click (5, 7) → type "hi"'
    assert describe_action(make_step(type="type", text="hi", x=0, y=0)) == 'click (0, 0) → type "hi"'
    assert describe_action(make_step(type="key", keys="ctrl+l")) == "key ctrl+l"
    assert describe_action(make_step(type="scroll", direction="down")) == "scroll down"
    assert describe_action(make_step(type="open_app", app="firefox")) == "open_app firefox"


def test_rtl_detection():
    assert is_rtl_text("مرحبا")
    assert is_rtl_text("🎤 مرحبا")
    assert not is_rtl_text("hello")
    assert not is_rtl_text("12 hello")


# ---------------------------------------------------------------- screen session

def test_screen_label_shows_current_and_earlier_screens_as_plain_text(h):
    from deskpilot.events import ScreenContext

    assert h.popup.screen_label.isHidden()
    h.publish(ScreenContext("Screen 2: <b>x</b>", ("Screen 1: bash",)))
    assert not h.popup.screen_label.isHidden()
    assert h.popup.screen_label.text() == "🖥 Screen 2: <b>x</b>\n↩ Screen 1: bash"
    assert h.popup.screen_label.textFormat() == Qt.TextFormat.PlainText


def test_new_chat_button_clears_only_when_the_core_confirms(h):
    from deskpilot.events import ChatCleared, NewChatIntent, ScreenContext

    h.publish(ScreenContext("Screen 1"), AnswerChunk("old answer"))
    QTest.mouseClick(h.popup.new_chat_button, Qt.MouseButton.LeftButton)
    assert h.sent == [NewChatIntent()]
    assert "old answer" in h.text()
    h.publish(ChatCleared())
    assert h.text() == "" and h.popup.screen_label.isHidden()


def test_memory_menu_sends_forget_and_pause(h):
    from deskpilot.events import ForgetIntent, NotesForgotten, PauseMemoryIntent, ScreenContext

    this_window, everything = h.popup.memory_button.menu().actions()[:2]
    this_window.trigger()
    everything.trigger()
    h.popup.pause_memory_action.trigger()
    assert h.sent == [ForgetIntent("window"), ForgetIntent("all"), PauseMemoryIntent(True)]
    assert h.popup.memory_button.text() == "Memory off"
    h.publish(NotesForgotten(3), ScreenContext("Screen 1: a.py", notes=2))
    assert "Forgot 3" in h.text()
    assert "2 notes from earlier chats" in h.popup.screen_label.text()


# ---------------------------------------------------------------- head start

def test_first_character_prepares_once_per_question(h):
    QTest.keyClicks(h.popup.input, "why")
    assert h.sent == [PrepareIntent()]
    QTest.keyClick(h.popup.input, Qt.Key.Key_Return)
    QTest.keyClicks(h.popup.input, "a")
    assert h.sent == [PrepareIntent(), TextIntent("why", "ask"), PrepareIntent()]


def test_typing_in_agent_mode_prepares_nothing(h):
    h.popup.mode_button.setChecked(True)
    QTest.keyClicks(h.popup.input, "why")
    assert h.sent == []


def test_up_brings_back_a_misheard_question_for_editing(h):
    from deskpilot.events import TranscriptReady

    h.publish(TranscriptReady("why did engine x fail"))
    QTest.keyClick(h.popup.input, Qt.Key.Key_Up)
    assert h.popup.input.text() == "why did engine x fail"


# ---------------------------------------------------------------- outside agents

def test_choosing_an_agent_and_model_applies_to_the_next_question():
    from deskpilot.events import AgentTarget

    bus, sent = EventBus(), []
    haiku, glm = AgentTarget("claude", "haiku"), AgentTarget("opencode", "z/glm")
    popup = Popup(bus, sent.append, None, agents=[haiku, glm])
    assert list(popup.agent_actions) == ["Local / محلي", "Claude Code · haiku", "OpenCode · glm"]
    popup.mode_button.setChecked(True)
    popup.agent_actions["Claude Code · haiku"].trigger()
    assert popup.mode == "ask" and not popup.mode_button.isEnabled()
    QTest.keyClicks(popup.input, "hi")  # no local head start for an outside answer
    QTest.keyClick(popup.input, Qt.Key.Key_Return)
    assert sent == [TextIntent("hi", "ask", haiku)]

    popup._set_folder("/home/dev/stock")
    popup.edits_box.setChecked(True)
    assert popup.agent == AgentTarget("claude", "haiku", "/home/dev/stock", True)
    popup._set_folder("")
    assert popup.agent == haiku  # no edits without a folder
    popup.agent_actions["Local / محلي"].trigger()
    assert popup.agent is None and popup.mode_button.isEnabled()
    popup.close()


def test_share_card_shows_titles_as_text_and_sends_the_choice(h):
    from deskpilot.events import AgentState, ShareProposed

    h.publish(ShareProposed("Claude Code · haiku", ("text of <b>x</b>",), can_attach_screen=True, attach_screen=False),
              StateChanged(AgentState.AWAITING_APPROVAL))
    preview = h.popup.preview
    assert not preview.isHidden() and preview.decision_label.textFormat() == Qt.TextFormat.PlainText
    preview.attach_box.setChecked(True)
    QTest.mouseClick(h.popup.approve_button, Qt.MouseButton.LeftButton)
    assert h.sent == [ApprovalIntent(True, attach_screen=True)]
    h.publish(StateChanged(AgentState.THINKING))
    assert preview.isHidden()

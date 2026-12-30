from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, Qt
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
    assert h.popup.status_label.text() == "Listening"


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
    h.publish(ErrorEvent("other", "cannot connect"))
    assert "cannot connect" in h.text()


def test_errors_are_words_for_people_and_told_once():
    bus = EventBus()
    popup = Popup(bus, [].append, FakeRecorder(), language="ar")
    raw = "Ollama is not running at http://127.0.0.1:11434"
    both = "Agent mode needs permission / يحتاج إذناً"
    for event in (ErrorEvent("ollama_down", raw), TaskFinished("error", raw),
                  ErrorEvent("model_missing", "Model 'x' not found. Run: ollama pull x"),
                  ErrorEvent("portal_denied", both), TaskFinished("error", both),
                  TaskFinished("error", "too many failed steps")):
        bus.publish(event)
    lines = popup.conversation.toPlainText().splitlines()
    assert len(lines) == 4 and "11434" not in lines[0] and "ollama serve" in lines[0]
    assert "ollama pull x" in lines[1] and lines[2] == "يحتاج إذناً" and lines[3] == "too many failed steps"
    popup.close()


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
    assert 290 <= h.popup.height() <= base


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

def test_screens_are_shown_with_untrusted_titles_as_plain_text(h):
    from deskpilot.events import ScreenContext, ScreenRef

    strip = h.popup.screens
    assert strip.isHidden()
    h.publish(ScreenContext(ScreenRef(2, "<b>x</b>", make_png()), (ScreenRef(1, "bash", make_png()),), notes=2))
    assert not strip.isHidden() and strip.title.text() == "<b>x</b>"
    assert strip.title.textFormat() == Qt.TextFormat.PlainText
    assert strip.note.text() == "Using notes from earlier chats: 2"
    first, second = strip._earlier
    assert not first.isHidden() and "bash" in first.toolTip() and second.isHidden()
    h.publish(ScreenContext(ScreenRef(3), (ScreenRef(1, "<img src=x>"),)))
    assert strip.title.text() == "Screen 3" and strip.note.isHidden() and "<" not in first.toolTip()


def test_new_chat_button_clears_only_when_the_core_confirms(h):
    from deskpilot.events import ChatCleared, NewChatIntent, ScreenContext, ScreenRef

    h.publish(ScreenContext(ScreenRef(1)), AnswerChunk("old answer"))
    QTest.mouseClick(h.popup.new_chat_button, Qt.MouseButton.LeftButton)
    assert h.sent == [NewChatIntent()]
    assert "old answer" in h.text()
    h.publish(ChatCleared())
    assert h.text() == "" and h.popup.screens.isHidden()


def test_memory_menu_sends_forget_and_pause(h):
    from deskpilot.events import ForgetIntent, NotesForgotten, PauseMemoryIntent

    this_window, everything = h.popup.memory_button.menu().actions()[:2]
    this_window.trigger()
    everything.trigger()
    h.popup.pause_memory_action.trigger()
    assert h.sent == [ForgetIntent("window"), ForgetIntent("all"), PauseMemoryIntent(True)]
    assert h.popup.memory_button.accessibleName() == "Memory is paused"
    h.publish(NotesForgotten(3))
    assert "Notes forgotten: 3" in h.text()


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
    assert list(popup.agent_actions) == ["On this computer", "Claude Code · haiku", "OpenCode · glm"]
    popup.mode_button.setChecked(True)
    popup.agent_actions["Claude Code · haiku"].trigger()
    assert popup.mode == "ask" and popup.mode_button.isHidden()
    QTest.keyClicks(popup.input, "hi")  # no local head start for an outside answer
    QTest.keyClick(popup.input, Qt.Key.Key_Return)
    assert sent == [TextIntent("hi", "ask", haiku)]

    popup._set_folder("/home/dev/stock")
    popup.edits_box.setChecked(True)
    assert popup.agent == AgentTarget("claude", "haiku", "/home/dev/stock", True)
    popup._set_folder("")
    assert popup.agent == haiku  # no edits without a folder
    popup.agent_actions["On this computer"].trigger()
    assert popup.agent is None and not popup.mode_button.isHidden()
    popup.close()


def test_share_card_shows_titles_as_text_and_sends_the_choice(h):
    from deskpilot.events import AgentState, ShareProposed

    h.publish(ShareProposed("Claude Code · haiku", window="<b>x</b>", characters=12, folder="/home/dev/stock",
                            edits=True, can_attach_screen=True),
              StateChanged(AgentState.AWAITING_APPROVAL))
    preview = h.popup.preview
    assert not preview.isHidden() and preview.decision_label.textFormat() == Qt.TextFormat.PlainText
    assert preview.decision_label.text().split("\n") == [
        "Your question", "Text of “<b>x</b>” (12 characters)", "It may read and change the files in /home/dev/stock"]
    assert h.popup.approve_button.text() == "Send" and not preview.attach_box.isChecked()
    preview.attach_box.setChecked(True)
    QTest.mouseClick(h.popup.approve_button, Qt.MouseButton.LeftButton)
    assert h.sent == [ApprovalIntent(True, attach_screen=True)]
    h.publish(StateChanged(AgentState.THINKING))
    assert preview.isHidden()


# ---------------------------------------------------------------- window

def drag(popup, dx, dy):
    header = popup.header
    start = QPoint(30, 10)
    QTest.mousePress(header, Qt.MouseButton.LeftButton, pos=start)
    # The window moves under the pointer, so the event position is worked out from the screen.
    target = header.mapToGlobal(start) + QPoint(dx, dy)
    QTest.mouseMove(header, header.mapFromGlobal(target))
    QApplication.processEvents()
    QTest.mouseRelease(header, Qt.MouseButton.LeftButton, pos=start)


def test_dragging_the_header_moves_the_window_and_is_remembered(tmp_path):
    from deskpilot.ui.place import WindowPlace

    path = tmp_path / "state" / "window.json"
    popup = Popup(EventBus(), [].append, None, place=WindowPlace(path))
    popup.show()
    before = popup.pos()
    drag(popup, 40, 60)
    assert popup.pos() == before + QPoint(40, 60)
    popup.toggle()
    popup.toggle()
    assert popup.pos() == before + QPoint(40, 60)
    popup.close()

    again = Popup(EventBus(), [].append, None, place=WindowPlace(path))
    assert again.pos() == before + QPoint(40, 60)
    QTest.mouseDClick(again.header, Qt.MouseButton.LeftButton)
    assert again.pos() == before and not path.exists()
    again.close()


def test_a_saved_place_off_screen_or_broken_is_not_used_as_is(tmp_path):
    from PySide6.QtCore import QRect, QSize

    from deskpilot.ui.place import WindowPlace, keep_inside

    area = QRect(0, 30, 1000, 700)
    assert keep_inside(QPoint(5000, 5000), QSize(520, 300), area) == QPoint(480, 430)
    assert keep_inside(QPoint(-50, 0), QSize(520, 900), area) == QPoint(0, 30)
    path = tmp_path / "window.json"
    path.write_text('{"x": "?"}')
    assert WindowPlace(path).position is None


def test_near_the_bottom_the_window_grows_upwards_and_returns(h):
    area = QApplication.primaryScreen().availableGeometry()
    h.popup.show()
    low = QPoint(area.x() + 20, area.y() + area.height() - h.popup.height())
    h.popup._place.save(low)
    h.popup._move_to_place()
    propose(h, None)
    g = h.popup.geometry()
    assert g.y() < low.y() and g.y() + g.height() <= area.y() + area.height()
    h.publish(TaskFinished("done", ""))
    assert h.popup.pos() == low


def test_the_window_keeps_its_size_until_the_answer_starts(h):
    # The area under it is blanked in captures: another size would waste the prepared screen.
    h.popup.show()
    size = h.popup.size()
    type_and_enter(h.popup, "a question " * 60)
    assert h.popup.size() == size
    h.publish(AnswerChunk("line\n\n" * 30))
    assert h.popup.height() > size.height()


def test_off_button_asks_the_app_to_quit_and_not_to_hide(h):
    quits, hides = [], []
    h.popup.quit_requested.connect(lambda: quits.append(1))
    h.popup.hide_requested.connect(lambda: hides.append(1))
    h.popup.off_button.click()
    assert quits == [1] and hides == []
    assert h.popup.off_button.toolTip() == "Quit DeskPilot"


def test_hide_button_asks_the_app_and_send_button_sends(h):
    asked = []
    h.popup.hide_requested.connect(lambda: asked.append(1))
    h.popup.hide_button.click()
    assert asked == [1]
    h.popup.input.setText("hi")
    h.popup.send_button.click()
    assert h.sent == [TextIntent("hi", "ask")]


def test_stop_takes_the_place_of_send_while_working(h):
    from deskpilot.events import AgentState

    assert h.popup.stop_button.isHidden() and not h.popup.send_button.isHidden()
    h.publish(StateChanged(AgentState.THINKING))
    assert not h.popup.stop_button.isHidden() and h.popup.send_button.isHidden()


# ---------------------------------------------------------------- words and formats

def test_arabic_window_is_right_to_left_and_speaks_one_language():
    bus = EventBus()
    popup = Popup(bus, [].append, None, language="ar")
    bus.publish(ErrorEvent("other", "no speech heard / لم أسمع كلاماً"))
    QApplication.processEvents()
    assert popup.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert popup.status_label.text() == "جاهز"
    text = popup.conversation.toPlainText()
    assert "لم أسمع كلاماً" in text and "no speech" not in text
    popup.close()


def test_every_phrase_exists_in_both_languages_with_the_same_values():
    import re

    from deskpilot.events import AgentState
    from deskpilot.ui.strings import _WORDS, detect_language, one_language

    for key, (english, arabic) in _WORDS.items():
        assert english and arabic, key
        assert sorted(re.findall(r"{\w+}", english)) == sorted(re.findall(r"{\w+}", arabic)), key
    assert {state.value for state in AgentState} <= set(_WORDS)
    assert detect_language("ar") == "ar" and detect_language("en") == "en"
    assert one_language("GET / 200", "ar") == "GET / 200"


def test_answers_show_formats_instead_of_marks_and_never_html(h):
    for piece in ("The **ca", "use** is `qty` in <b>x</b>\n\n1. Open it\n```\na ** b\n```"):
        h.publish(AnswerChunk(piece))
    h.publish(AnswerDone("x"))
    assert h.text() == "The cause is qty in <b>x</b>\n1. Open it\na ** b"
    cursor = h.popup.conversation.textCursor()
    cursor.setPosition(6)
    assert cursor.charFormat().fontWeight() > 500


def test_text_stays_readable_over_a_white_window_at_every_allowed_opacity():
    from PySide6.QtGui import QColor

    from deskpilot.config import UIConfig
    from deskpilot.ui.theme import AMBER, CYAN, MUTED, SLATE, TEXT, clamp_opacity

    def luminance(r, g, b):
        parts = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    def contrast(color, opacity):
        glass = [c * opacity + 1 - opacity for c in QColor(SLATE).getRgbF()[:3]]
        return (luminance(*QColor(color).getRgbF()[:3]) + 0.05) / (luminance(*glass) + 0.05)

    assert all(contrast(c, UIConfig().opacity) >= 4.5 for c in (TEXT, MUTED, CYAN, AMBER))
    assert contrast(TEXT, clamp_opacity(0.0)) >= 3


@pytest.mark.parametrize("layouts,language", [
    ("[('xkb', 'us'), ('xkb', 'ara')]", "ar"), ("   X11 Layout: us,iq", "ar"), ("   X11 Layout: us,ir", "en"), ("", "en")])
def test_language_follows_the_keyboard(monkeypatch, layouts, language):
    from deskpilot.ui import strings

    monkeypatch.setattr(strings, "_keyboard_layouts", lambda: layouts)
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(name, raising=False)
    assert strings.detect_language("auto") == language
    monkeypatch.setenv("LANG", "ar_IQ.UTF-8")
    assert strings.detect_language("auto") == "ar"


@pytest.mark.parametrize("text,shown", [("*there is more*", "there is more"), ("2 * 3 * 4", "2 * 3 * 4"), ("a*b*c", "a*b*c")])
def test_asides_lose_their_stars_but_sums_keep_them(h, text, shown):
    h.publish(AnswerChunk(text))
    assert h.text() == shown


def test_a_source_mark_on_its_own_line_joins_the_sentence(h):
    h.publish(AnswerChunk("سبع سنوات.\n\n[B]\n\nثم **تُحذف**.\n[A] [C]"))
    assert h.text() == "سبع سنوات. [B]\nثم تُحذف. [A] [C]"


def test_the_card_shows_all_of_a_long_text_before_it_is_typed(h):
    text = "echo hello " + "x" * 200 + "\nlast line"
    for kind in ({"type": "type"}, {"type": "set_text", "element": 1}):
        h.publish(ActionProposed(make_step(text=text, **kind), Decision.CONFIRM, "long"))
        assert not h.popup.preview.full_text.isHidden()
        assert h.popup.preview.full_text.toPlainText() == text
    h.publish(ActionProposed(make_step(type="type", text="hi"), Decision.CONFIRM, "short"))
    assert h.popup.preview.full_text.isHidden()


def test_the_card_never_renders_markup_and_shows_characters_that_disguise_text(h):
    step = Step(thought="<b>Safe</b>", action=Action(type="type", text="a\u202eb"))
    h.publish(ActionProposed(step, Decision.CONFIRM, ""))
    preview = h.popup.preview
    assert preview.thought_label.textFormat() is Qt.TextFormat.PlainText
    assert preview.thought_label.text() == "<b>Safe</b>"
    assert "a<U+202E>b" in preview.action_label.text()


# ---------------------------------------------------------------- the sky and the empty chat

def test_an_empty_chat_offers_what_to_ask_and_goes_away_with_the_first_question(h):
    from deskpilot.events import ChatCleared

    h.popup.show()
    assert h.popup.start.isVisible() and h.text() == ""
    size = h.popup.size()
    type_and_enter(h.popup, "why?")
    assert not h.popup.start.isVisible() and h.popup.size() == size
    h.publish(ChatCleared())
    assert h.popup.start.isVisible()


def test_the_choices_of_an_empty_chat_are_the_modes_of_the_header(h):
    h.popup.start.choices["documents"].click()
    assert h.popup._with_documents and not h.popup._with_computer
    h.popup.start.choices["computer"].click()
    assert h.popup._with_computer and not h.popup._with_documents
    h.popup.start.choices["screen"].click()
    assert h.popup._about_screen


def test_the_horizon_has_the_colour_of_the_state(h):
    from deskpilot.ui.theme import AMBER, CYAN, GREEN

    for state, color in ((AgentState.LISTENING, GREEN), (AgentState.AWAITING_APPROVAL, AMBER), (AgentState.IDLE, CYAN)):
        h.publish(StateChanged(state))
        assert h.popup._card.light.name() == color


def test_the_fonts_that_come_with_the_window_are_used(h):
    from PySide6.QtGui import QFontInfo

    h.popup.show()
    assert QFontInfo(h.popup.input.font()).family() == "IBM Plex Sans Arabic"
    assert QFontInfo(h.popup.status_label.font()).family() == "El Messiri"


def test_questions_and_code_get_their_panels(h):
    h.popup.show()
    type_and_enter(h.popup, "why?")
    h.publish(AnswerChunk("Do this:\n```\na\nb\n```\nDone."))
    assert len(h.popup.conversation._panels()) == 2  # the question, and one for both lines of code


def test_the_policy_speaks_the_language_of_the_window():
    from deskpilot.core.policy import SafetyPolicy
    from deskpilot.platform.base import UiElement
    from deskpilot.ui.strings import decision_words

    policy = SafetyPolicy(False)
    field = UiElement(1, "text", "Name", "files", 1, (0,), editable=True, text="old")
    verdicts = [
        policy.evaluate(make_step(type="wait")),
        policy.evaluate(make_step(type="click", x=1, y=1)),
        policy.evaluate(make_step(type="click", x=1, y=1), target_text="Send"),
        policy.evaluate(make_step(type="click", x=1, y=1), window_app="gnome-control-center"),
        policy.evaluate(make_step(type="click")),
        policy.evaluate(make_step(type="type", text="a\nb")),
        policy.evaluate(make_step(type="type", text="sudo ls")),
        policy.evaluate(make_step(type="type", text="x"), window_title="Password"),
        policy.evaluate(make_step(type="key", keys="ctrl+w")),
        policy.evaluate(make_step(type="key", keys="Return"), last_action=Action(type="type", text="x")),
        policy.evaluate(make_step(type="open_app", app="settings")),
        policy.evaluate(make_step(type="press", element=9)),
        policy.evaluate(make_step(type="set_text", element=1, text="x"), element=field),
        SafetyPolicy().evaluate(make_step(type="click", x=1, y=1)),
    ]
    assert len({v.reason for v in verdicts}) == len(verdicts)
    for verdict in verdicts:
        words = decision_words(verdict.decision.value, verdict.reason, "ar")
        assert is_rtl_text(words) and verdict.reason not in words, verdict.reason
        assert decision_words(verdict.decision.value, verdict.reason, "en") == f"{verdict.decision.value}: {verdict.reason}"


def test_the_strained_dial_is_the_largest(h):
    from deskpilot.core.system_status import GIB, SystemStatus

    calm = SystemStatus(10, "x", 8, 4 * GIB, 32 * GIB)
    rings = lambda: {name: dial.ring for name, dial in h.popup.gauges.dials.items()}  # noqa: E731
    h.popup.gauges.show_status(calm)
    assert len(set(rings().values())) == 1
    h.popup.gauges.show_status(SystemStatus(10, "x", 8, 31 * GIB, 32 * GIB))
    assert max(rings(), key=rings().get) == "memory" and len(set(rings().values())) == 2

"""Which screens a conversation remembers, and how they are sent to the model."""

import asyncio

from PIL import Image

from deskpilot.core.prompts import build_session_messages
from deskpilot.core.screen_session import IDLE_SECONDS, ScreenSession
from deskpilot.events import ChatCleared, NewChatIntent, ScreenContext, ScreenRef, TextIntent
from deskpilot.platform.base import FakeUiTree, Frame, WindowNode, WindowText

from test_orchestrator import FakeModel, make


def frame(color="black", patch=None):
    image = Image.new("RGB", (640, 360), color)
    if patch:
        image.paste("white", patch)
    return Frame(image, 1.0, image.size)


def numbers(session):
    return [s.number for s in session.earlier]


LOG = "Application: editor\nWindow title: a.log\nText:\nline one\nline two\nline three"
CODE = "Application: editor\nWindow title: b.py\nText:\nimport json\ndef main():"


def test_other_document_in_the_same_app_is_a_new_screen_even_if_it_looks_alike():
    s = ScreenSession()
    s.observe(frame(), LOG, "editor", "a.log", 0)
    s.observe(frame(), CODE, "editor", "b.py", 1)
    assert (s.current.number, numbers(s)) == (2, [1])
    assert s.earlier[0].text == LOG


def test_new_output_in_the_same_window_refreshes_the_screen():
    s = ScreenSession()
    s.observe(frame(), LOG, "term", "bash", 0)
    s.observe(frame(), LOG + "\nline four", "term", "bash", 1)
    assert s.current.number == 1 and s.earlier == []
    assert "line four" in s.current.text


def test_going_back_keeps_the_original_number_and_the_other_screen():
    s = ScreenSession()
    s.observe(frame(), LOG, "editor", "a.log", 0)
    s.observe(frame("white"), "", "", "", 1)
    s.observe(frame(), LOG, "editor", "a.log", 2)
    assert (s.current.number, numbers(s)) == (1, [2])


def test_windows_without_text_are_told_apart_by_image():
    s = ScreenSession()
    s.observe(frame(), "", "", "", 0)
    s.observe(frame(patch=(0, 0, 30, 20)), "", "", "", 1)
    assert s.earlier == []
    s.observe(frame("white"), "", "", "", 2)
    assert s.current.number == 2


def test_only_three_screens_are_kept_and_they_expire():
    s = ScreenSession()
    for i, app in enumerate("abcd"):
        s.observe(frame(), LOG, app, "", i)
    assert (s.current.number, numbers(s)) == (4, [2, 3])
    s.observe(frame(), LOG, "e", "", 3 + IDLE_SECONDS + 1)
    assert s.current.number == 5 and s.earlier == []


def test_earlier_screen_is_sent_with_the_last_question_asked_on_it():
    s = ScreenSession()
    a = s.observe(frame(), LOG, "editor", "a.log", 0)
    s.remember("q1", "a1", a, 6)
    s.remember("q2", "a2", a, 6)
    b = s.observe(frame("white"), "", "", "", 1)
    messages = build_session_messages("q3", b, s.earlier, s.history)
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user", "assistant", "user"]
    assert messages[1]["content"] == "[On screen 1] q1" and "images" not in messages[1]
    assert "line two" in messages[3]["content"] and len(messages[3]["images"]) == 1
    assert "SCREEN 2 (current" in messages[-1]["content"] and len(messages[-1]["images"]) == 1


def test_earlier_screen_survives_when_its_questions_left_the_history():
    s = ScreenSession()
    a = s.observe(frame(), LOG, "editor", "a.log", 0)
    s.remember("q1", "a1", a, 2)
    b = s.observe(frame("white"), "", "", "", 1)
    s.remember("q2", "a2", b, 2)
    s.remember("q3", "a3", b, 2)
    messages = build_session_messages("q4", b, s.earlier, s.history, 2)
    assert "line two" in messages[1]["content"] and "Question" not in messages[1]["content"]


def tree(app, *lines):
    return WindowText(app, app, (WindowNode("text", text="\n".join(lines)),))


async def test_follow_up_after_switching_windows_still_has_the_first_screen():
    ui = FakeUiTree()
    ui.window_text = tree("terminal", "KeyError: 'qty'")
    h = make(model=FakeModel(), ui_tree=ui)
    await h.run(TextIntent("what error?"))
    assert "SCREEN" not in h.model.chat_messages[0][-1]["content"]  # one screen: plain prompt
    ui.window_text = tree("browser", "dashboard")
    await h.run(TextIntent("which item caused it?"))
    sent = h.model.chat_messages[1]
    assert "KeyError" in sent[1]["content"] and "dashboard" in sent[-1]["content"]
    assert h.of(ScreenContext)[-1] == ScreenContext(ScreenRef(2, "browser"), (ScreenRef(1, "terminal"),))


async def test_new_chat_forgets_history_and_screens():
    ui = FakeUiTree()
    ui.window_text = tree("terminal", "secret output")
    h = make(model=FakeModel(), ui_tree=ui)
    await h.run(TextIntent("one"))
    await h.orch.handle(NewChatIntent())
    ui.window_text = tree("browser", "dashboard")
    await h.run(TextIntent("two"))
    sent = h.model.chat_messages[1]
    assert len(sent) == 2 and "secret output" not in str(sent)
    assert h.of(ChatCleared)
    assert h.of(ScreenContext)[-1] == ScreenContext(ScreenRef(1, "browser"))


async def test_new_chat_stops_a_running_answer_first():
    class Slow(FakeModel):
        async def chat_stream(self, messages, voice=False, temperature=None):
            yield "partial"
            await asyncio.sleep(60)

    h = make(model=Slow())
    await h.orch.handle(TextIntent("one"))
    await asyncio.sleep(0.01)
    await h.orch.handle(NewChatIntent())
    assert isinstance(h.events[-1], ChatCleared)


def test_older_screens_with_text_go_without_their_image():
    s = ScreenSession()
    a = s.observe(frame(), LOG, "editor", "a.log", 0)
    s.remember("q1", "a1", a, 6)
    b = s.observe(frame(), CODE, "editor", "b.py", 1)
    s.remember("q2", "a2", b, 6)
    c = s.observe(frame("white"), "", "", "", 2)
    messages = build_session_messages("q3", c, s.earlier, s.history)
    assert "line two" in messages[1]["content"] and "images" not in messages[1]
    assert "def main" in messages[3]["content"] and messages[3]["images"]
    assert "SCREEN 1 (a.log), SCREEN 2 (b.py)" in messages[-1]["content"]

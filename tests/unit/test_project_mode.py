"""Asking about a folder of code, from the window to the answer."""

from __future__ import annotations

import asyncio
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog

from deskpilot.events import (
    AgentTarget, AnswerDone, ErrorEvent, EventBus, NewChatIntent, OpenProjectIntent, ProjectOpened, ProjectSources, ProjectStep,
    ScreenContext, StopIntent, TaskFinished, TextIntent,
)
from deskpilot.ui.popup import Popup
from tests.unit.test_orchestrator import FakeModel, make

_app = QApplication.instance() or QApplication([])


class Coder(FakeModel):
    def __init__(self) -> None:
        super().__init__()
        self.asked: list = []
        self.hold: asyncio.Event | None = None

    async def chat_with_tools(self, messages, tools):
        self.asked.append(list(messages))
        if self.hold is not None:
            await self.hold.wait()
        if messages[-1]["role"] == "tool":
            return {"role": "assistant", "content": "It is [cart.py:2] and [user.py:1]."}
        if "not shown" in messages[-1]["content"]:
            return {"role": "assistant", "content": "It is [cart.py:2] and [user.py:1]."}
        return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "search", "arguments": {"text": "pay"}}}]}


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "cart.py").write_text("class Cart:\n    def pay(self): ...\n")
    (tmp_path / "user.py").write_text("class User: ...\n")
    return str(tmp_path)


async def opened(h, folder):
    await h.orch.handle(OpenProjectIntent(folder))
    await asyncio.gather(*h.orch._adding)


async def test_opening_a_folder_tells_what_is_in_it(folder):
    h = make(model=Coder())
    await opened(h, folder)
    assert [(e.folder, e.files, e.languages) for e in h.of(ProjectOpened)] == [(folder, 2, (("Python", 2),))]


async def test_a_folder_that_cannot_be_used_is_an_error(tmp_path):
    h = make(model=Coder())
    await opened(h, str(tmp_path / "gone"))
    assert h.of(ErrorEvent) and not h.of(ProjectOpened)


async def test_a_question_shows_steps_answer_and_sources_without_the_screen(folder):
    h = make(model=Coder())
    await h.run(TextIntent("Where is pay?", project=folder))
    assert h.of(ProjectStep) == [ProjectStep("search", "pay", 1)]
    assert h.of(AnswerDone)[0].text.startswith("It is")
    assert h.of(ProjectSources) == [ProjectSources(("cart.py:2",), ("user.py:1",))]
    assert not h.of(ScreenContext) and not h.of(ErrorEvent)


async def test_questions_follow_each_other_until_a_new_chat(folder):
    h = make(model=Coder())
    await h.run(TextIntent("Where is pay?", project=folder))
    await h.run(TextIntent("Who calls it?", project=folder))
    assert any(m["content"] == "Where is pay?" for m in h.model.asked[-1])
    await h.orch.handle(NewChatIntent())
    await h.run(TextIntent("Again?", project=folder))
    assert not any(m["content"] == "Where is pay?" for m in h.model.asked[-1])


async def test_stop_works_while_the_model_thinks(folder):
    h = make(model=Coder())
    h.model.hold = asyncio.Event()
    await h.orch.handle(TextIntent("Where is pay?", project=folder))
    while not h.model.asked:
        await asyncio.sleep(0.01)
    await h.orch.handle(StopIntent())
    assert [e.reason for e in h.of(TaskFinished)] == ["stopped"] and not h.of(AnswerDone)


async def test_a_late_answer_does_not_enter_the_talk_about_another_folder(folder, tmp_path_factory):
    other = tmp_path_factory.mktemp("other")
    (other / "x.py").write_text("x")
    h = make(model=Coder())
    h.model.hold = asyncio.Event()
    await h.orch.handle(TextIntent("Where is pay?", project=folder))
    while not h.model.asked:
        await asyncio.sleep(0.01)
    await opened(h, str(other))
    h.model.hold.set()
    await h.orch.wait_idle()
    assert h.of(AnswerDone) and h.orch._project_talk == []


# ---------------------------------------------------------------- the window

@pytest.fixture
def popup():
    bus, sent = EventBus(), []
    window = Popup(bus, sent.append, None, agents=[AgentTarget("claude", "haiku")])
    window.sent, window.tell = sent, bus.publish
    yield window
    window.close()
    window.deleteLater()


OPENED = ProjectOpened("/code/shop", "shop", 2, (("Python", 2),), ("README.md",))


def test_choosing_a_folder_opens_it_and_questions_carry_it(popup, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: "/code/shop")
    popup.project_action.trigger()
    assert popup.sent[-1] == OpenProjectIntent("/code/shop")
    assert popup._about_screen  # until its files are known
    popup.tell(OPENED)
    assert popup.project_action.isChecked() and not popup.folder_button.isHidden() and popup.folder_button.text() == "shop"
    assert popup.edits_box.isHidden() and popup.mode_button.isHidden() and "Python 2" in popup.conversation.toPlainText()
    popup._ask("Where is pay?")
    assert popup.sent[-1] == TextIntent("Where is pay?", project="/code/shop")


def test_cancelling_the_choice_changes_nothing(popup, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: "")
    before = list(popup.sent)
    popup.project_action.trigger()
    assert popup.sent == before and popup.agent_actions[popup._t("local")].isChecked()
    popup.tell(OPENED)
    popup.folder_button.click()
    assert popup._project == "/code/shop" and popup.project_action.isChecked()


def test_the_folder_does_not_go_along_to_an_outside_agent(popup):
    popup.tell(OPENED)
    popup._choose_agent(AgentTarget("claude", "haiku"))
    assert popup.agent.folder == "" and popup._project == ""
    popup._choose_agent(None)
    popup._ask("hello")
    assert popup.sent[-1].project == "" and popup.folder_button.isHidden()


def test_a_long_list_of_unread_places_is_cut(popup):
    popup.tell(OPENED)
    popup.tell(ProjectSources((), tuple(f"f{i}.py" for i in range(9))))
    text = popup.conversation.toPlainText()
    assert "f3.py" in text and "f4.py" not in text and "(+5)" in text


def test_steps_and_sources_are_shown(popup):
    popup.tell(OPENED)
    for event in (ProjectStep("search", "pay", 3), ProjectStep("read", "cart.py", 20, 5), AnswerDone("Here."),
                  ProjectSources(("cart.py:2",), ("user.py:1",))):
        popup.tell(event)
    text = popup.conversation.toPlainText().replace("\u2068", "").replace("\u2069", "")
    assert "pay (3)" in text and "cart.py:5-24" in text and "cart.py:2" in text and "check it yourself: user.py:1" in text

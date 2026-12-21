"""Notes about windows: filing, recalling, forgetting, and how they reach the model."""

import stat

import pytest
from test_orchestrator import FakeModel, make

from deskpilot.config import Config
from deskpilot.core.prompts import ASK_NOTE_RULE, build_ask_messages, format_memory
from deskpilot.core.window_memory import (
    MAX_NOTES_PER_WINDOW,
    MemoryStore,
    WindowMemory,
    content_hash,
)
from deskpilot.events import (
    ForgetIntent,
    NewChatIntent,
    NotesForgotten,
    PauseMemoryIntent,
    ScreenContext,
    TextIntent,
)
from deskpilot.headless import make_memory
from deskpilot.platform.base import FakeUiTree, WindowNode, WindowText

DAY = 86400


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def memory(clock):
    return WindowMemory(clock=clock)


def questions(notes):
    return [n.question for n in notes]


def test_notes_come_back_for_the_same_window_only(memory):
    memory.add("editor", "a.py", "about a", "x")
    memory.add("viewer", "b.pdf", "about b", "x")
    recall = memory.recall("editor", "a.py", "hello")
    assert questions(recall.window) == ["about a"] and recall.app == ()
    assert len(memory.recall("calculator", "Calculator", "hello")) == 0


def test_unsaved_and_unread_markers_do_not_change_the_window(memory):
    memory.add("editor", "• a.py", "q", "x")
    assert len(memory.recall("editor", "a.py", "?").window) == 1
    assert len(memory.recall("editor", "(2) a.py", "?").window) == 1


def test_other_windows_of_the_app_are_matched_by_words(memory):
    memory.add("editor", "a.py", "rename the limit", "ok")
    for i in range(5):
        memory.add("editor", f"{i}.txt", f"unrelated {i}", "ok")
    recall = memory.recall("editor", "log.txt", "what did I want to rename?")
    assert "rename the limit" in questions(recall.app) and len(recall.app) == 2


def test_an_old_note_is_found_by_its_words_among_many(memory):
    memory.add("editor", "a.py", "tests live in the checks folder", "ok")
    for i in range(12):
        memory.add("editor", "a.py", f"question {i}", "ok")
    window = memory.recall("editor", "a.py", "where do the tests live?").window
    assert questions(window)[0] == "tests live in the checks folder"
    assert questions(window)[-1] == "question 11" and len(window) == 5


def test_notes_expire_and_are_capped(memory, clock):
    for i in range(MAX_NOTES_PER_WINDOW + 5):
        memory.add("editor", "a.py", f"q{i}", "x")
    assert memory.forget_window("editor", "a.py") == MAX_NOTES_PER_WINDOW
    memory.add("editor", "a.py", "old", "x")
    clock.t += 31 * DAY
    assert len(memory.recall("editor", "a.py", "?")) == 0


@pytest.mark.parametrize("app", ["", "org.keepassxc.KeePassXC", "seahorse", "Bitwarden"])
def test_unknown_and_password_apps_are_never_remembered(memory, app):
    assert memory.add(app, "x", "q", "a") is None
    assert memory.forget_all() == 0


def test_pause_stops_adding_and_recalling_but_keeps_notes(memory):
    memory.add("editor", "a.py", "kept", "x")
    memory.paused = True
    memory.add("editor", "a.py", "not stored", "x")
    assert len(memory.recall("editor", "a.py", "?")) == 0
    memory.paused = False
    assert questions(memory.recall("editor", "a.py", "?").window) == ["kept"]


def test_format_says_how_old_a_note_is_and_whether_the_window_changed(memory, clock):
    memory.add("term", "bash", "why?", "disk full", content_hash("old output"))
    memory.add("term", "htop", "cpu?", "fine")
    clock.t += 2 * DAY
    recall = memory.recall("term", "bash", "?")
    changed = format_memory(recall, clock(), content_hash("new output"))
    assert "[2 days ago, the window showed other content then] User said: why? | Your reply then: disk full" in changed
    assert "window 'htop'" in changed
    assert "other content" not in format_memory(recall, clock(), content_hash("old output"))


def test_store_survives_a_restart_is_private_and_goes_away_when_empty(tmp_path, clock):
    path = tmp_path / "state" / "memory.json"
    WindowMemory(MemoryStore(path), clock=clock).add("editor", "a.py", "سؤال", "جواب")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    again = WindowMemory(MemoryStore(path), clock=clock)
    assert questions(again.recall("editor", "a.py", "?").window) == ["سؤال"]
    again.forget_all()
    assert not path.exists()


def test_a_broken_store_is_ignored(tmp_path):
    path = tmp_path / "memory.json"
    path.write_text("{not json")
    assert WindowMemory(MemoryStore(path)).forget_all() == 0


def test_nothing_is_written_to_disk_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    cfg = Config()
    make_memory(cfg).add("editor", "a.py", "q", "a")
    assert list(tmp_path.rglob("*")) == []
    cfg.memory.persist = True
    make_memory(cfg).add("editor", "a.py", "q", "a")
    assert (tmp_path / "deskpilot" / "memory.json").exists()
    cfg.memory.enabled = False
    assert make_memory(cfg) is None


# ---------------------------------------------------------------- through the orchestrator

def chat(memory):
    ui = FakeUiTree()
    ui.window_text = WindowText("editor", "a.py", (WindowNode("text", text="code"),))
    h = make(model=FakeModel(), ui_tree=ui)
    h.orch._memory = memory
    return h


async def test_notes_reach_the_next_chat_but_are_not_repeated_in_the_same_one(memory):
    h = chat(memory)
    await h.run(TextIntent("remember REORDER"))
    await h.run(TextIntent("second"))
    assert "MEMORY" not in str(h.model.chat_messages[1])
    await h.orch.handle(NewChatIntent())
    await h.run(TextIntent("third"))
    sent = h.model.chat_messages[2]
    assert "MEMORY" in sent[0]["content"] and "remember REORDER" in sent[-1]["content"]
    assert h.of(ScreenContext)[-1].notes == 2


async def test_forget_and_pause_intents(memory):
    h = chat(memory)
    await h.run(TextIntent("one"))
    await h.orch.handle(ForgetIntent("window"))
    assert h.of(NotesForgotten) == [NotesForgotten(1)]
    await h.orch.handle(PauseMemoryIntent(True))
    await h.run(TextIntent("two"))
    await h.orch.handle(ForgetIntent("all"))
    assert h.of(NotesForgotten)[-1] == NotesForgotten(0)


@pytest.mark.parametrize("text,is_note", [
    ("Is the total correct?", False),
    ("هل المجموع صحيح؟", False),
    ("Omar will review it on Monday.", True),
])
def test_acknowledgement_rule_is_not_sent_with_questions(text, is_note):
    # With questions it cut answers to half their length and broke the sums in them.
    system = build_ask_messages(text, None, None)[0]["content"]
    assert (ASK_NOTE_RULE in system) is is_note

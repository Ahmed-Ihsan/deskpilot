"""The eye in the header: whether DeskPilot may look at the screen at all."""

import asyncio
import json

import pytest
from test_agents import desk
from test_desktop import Access, desktop  # noqa: F401 - a fixture
from test_orchestrator import FakeModel, agent, make
from test_popup import _app

import deskpilot.app as app_module
from deskpilot.config import Config
from deskpilot.core.specialties import TEACH
from deskpilot.events import AgentState, AgentTarget, AudioIntent, EventBus, LessonIntent, PrepareIntent, ScreenContext, TextIntent
from deskpilot.platform.gnome_wayland.portal_session import RemoteDesktopSession, StreamInfo
from deskpilot.platform.base import PermissionDenied, PlatformError
from deskpilot.profile import Profile, ProfileStore
from deskpilot.ui.popup import Popup

HAIKU = AgentTarget("claude", "haiku")


# ---------------------------------------------------------------- the choice

def test_the_choice_is_kept_and_on_for_those_who_never_made_one(tmp_path):
    store = ProfileStore(tmp_path / "profile.json")
    (tmp_path / "profile.json").write_text(json.dumps({"companion": "leo", "ready": True}), encoding="utf-8")
    assert store.load().see_screen
    store.save(Profile(see_screen=False))
    assert not store.load().see_screen


# ---------------------------------------------------------------- the core

async def test_nothing_is_captured_while_off():
    h = make()
    await h.orch.allow_looking(False)
    h.orch.attach_platform(h.screen, h.sink)  # even if someone still tries
    await h.orch.handle(PrepareIntent())
    await h.run(TextIntent("what is this?"))
    assert "images" not in h.model.chat_messages[-1][-1] and not h.of(ScreenContext)
    assert h.orch._prepared is None
    await h.orch.allow_looking(True)
    h.orch.attach_platform(h.screen, h.sink)
    await h.run(TextIntent("and now?"))
    assert h.model.chat_messages[-1][-1]["images"]


async def test_the_window_text_is_not_read_either():
    h, agents, _ = desk()
    await h.orch.allow_looking(False)
    h.respond_to_approvals(True)
    await h.run(TextIntent("why?", agent=HAIKU))
    assert "code here" not in agents.requests[0].prompt and agents.requests[0].image_b64 is None


async def test_turning_off_stops_a_desktop_task_and_never_asks_the_system():
    model = FakeModel()
    model.gate = asyncio.Event()
    h = make(model=model)
    await h.orch.handle(agent())
    await model.plan_started.wait()
    await h.orch.allow_looking(False)
    assert model.plan_cancelled and h.finished()[-1].reason == "stopped"
    asked = []

    async def ensure():
        asked.append(1)

    h.orch._ensure_platform = ensure
    await h.run(agent())
    assert asked == [] and "turned off" in h.errors()[-1].message


async def test_turning_off_cancels_what_waits_to_be_shared():
    h, agents, _ = desk()
    await h.orch.handle(TextIntent("why?", agent=HAIKU))
    await h.wait_state(AgentState.AWAITING_APPROVAL)
    await h.orch.allow_looking(False)
    assert agents.requests == [] and h.orch.state is AgentState.IDLE


async def test_turning_off_leaves_a_talk_with_the_companion_alone():
    model, go = FakeModel(), asyncio.Event()

    async def slowly(messages, voice=False, **_):
        yield "Hello"
        await go.wait()
        yield " there"

    model.chat_stream = slowly
    h = make(model=model)
    await h.orch.handle(TextIntent("hi", to_suhail=True))
    await h.wait_state(AgentState.ANSWERING)
    await h.orch.allow_looking(False)
    go.set()
    await h.orch.wait_idle()
    assert h.finished() == [] or h.finished()[-1].reason != "stopped"
    assert h.orch.state is AgentState.IDLE and not h.errors()


async def test_turning_off_while_a_question_is_heard_answers_without_the_screen(monkeypatch):
    monkeypatch.setattr("deskpilot.core.orchestrator.trim_to_speech", lambda wav: wav)
    model, heard, go = FakeModel(), asyncio.Event(), asyncio.Event()

    async def transcribe(wav, names=()):
        heard.set()
        await go.wait()
        return "what is this?"

    model.transcribe = transcribe
    h = make(model=model)
    await h.orch.handle(AudioIntent(b"wav", "ask"))
    await heard.wait()
    await h.orch.allow_looking(False)
    go.set()
    await h.orch.wait_idle()
    assert "images" not in model.chat_messages[-1][-1] and not h.of(ScreenContext)


async def test_a_lesson_about_the_screen_says_why_it_cannot_start():
    h = make()
    await h.orch.allow_looking(False)
    await h.run(LessonIntent("Teach me this", "screen"))
    assert "turned off" in h.errors()[-1].message


# ---------------------------------------------------------------- the window

def test_the_eye_tells_and_shows_the_choice():
    popup, told = Popup(EventBus(), [].append, None, agents=[HAIKU]), []
    popup.seeing_changed.connect(told.append)
    popup.mode_button.setChecked(True)
    popup.screens.show()
    popup.screen_button.click()
    assert told == [False] and popup.mode == "ask"
    assert popup.mode_button.isHidden() and popup.screens.isHidden()
    assert "do not look" in popup.screen_button.toolTip() and "screen" not in popup.input.placeholderText()
    popup._choose_agent(HAIKU)
    popup._choose_agent(None)
    assert popup.mode_button.isHidden()
    popup._apply_state(AgentState.THINKING)
    assert popup.status_label.text() == "Thinking"
    popup.screen_button.click()
    assert told == [False, True] and not popup.mode_button.isHidden()
    assert popup.input.placeholderText() == "Ask about your screen"
    popup.deleteLater()


def test_buttons_about_the_screen_say_that_it_is_off():
    sent = []
    popup = Popup(EventBus(), sent.append, None, sees=False)
    for action in (*popup._pack.actions, TEACH):
        if action.kind in ("ask", "teach"):
            popup._do(action)
    assert sent == [] and popup.conversation.toPlainText().count("turned off") == 2 and not popup._in_lesson
    popup.deleteLater()


def test_the_control_button_does_not_come_back_where_it_does_not_belong():
    popup = Popup(EventBus(), [].append, None, sees=False, companion=True)
    assert popup.mode_button.isHidden()
    popup._ask_about_computer(True)
    words = popup.input.placeholderText()
    popup.screen_button.click()
    assert popup.mode_button.isHidden() and popup.input.placeholderText() == words
    popup.deleteLater()


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_state_fits_beside_the_buttons(language):
    popup = Popup(EventBus(), [].append, None, companion=True, language=language)
    popup.show()
    for state in AgentState:
        popup._apply_state(state)
        _app.processEvents()
        assert popup.status_label.width() >= popup.status_label.sizeHint().width(), state
    popup.deleteLater()


# ---------------------------------------------------------------- GNOME's session

class Session:
    """Stands in for the portal session; ``gate`` is its dialog."""

    def __init__(self):
        self.started, self.starts, self.closes, self.gate, self.refuses = False, 0, 0, None, False

    async def start(self):
        self.starts += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.refuses:
            raise PermissionDenied("no")
        self.started = True

    async def close(self):
        self.closes += self.started
        self.started = False


@pytest.fixture
def gnome(monkeypatch, tmp_path):
    monkeypatch.setattr(app_module, "SYSTEM", "linux")
    h = make()
    app = app_module.DeskPilotApp(Config())
    app.profiles, app.profile = ProfileStore(tmp_path / "profile.json"), Profile()
    app.session, app.orch, app.bus = Session(), h.orch, h.orch._bus
    app._portal_lock = asyncio.Lock()
    app.orch.attach_platform(None, None)
    app.errors = h.errors
    return app


async def settle(app):
    async with asyncio.timeout(5):
        while app._tasks:
            await asyncio.gather(*app._tasks)


async def test_off_closes_the_session_and_on_opens_it_again(gnome):
    await gnome._open_portal()
    assert gnome.session.started and gnome.orch._screen is not None
    gnome._change_seeing(False)
    await settle(gnome)
    assert not gnome.session.started and gnome.orch._screen is None and not gnome.profiles.load().see_screen
    await gnome._open_portal()
    assert gnome.session.starts == 1
    gnome._change_seeing(True)
    await settle(gnome)
    assert gnome.session.started and gnome.orch._screen is not None and gnome.profiles.load().see_screen


async def test_two_quick_clicks_leave_it_seeing(gnome):
    await gnome._open_portal()
    gnome._change_seeing(False)
    gnome._change_seeing(True)
    await settle(gnome)
    assert gnome.session.started and gnome.orch._screen is not None


@pytest.mark.parametrize("refuses", [False, True])
async def test_turning_off_while_the_system_asks(gnome, refuses):
    gnome.session.gate, gnome.session.refuses = asyncio.Event(), refuses
    gnome._spawn(gnome._open_portal())
    await asyncio.sleep(0)
    gnome._change_seeing(False)
    await asyncio.sleep(0.01)
    gnome.session.gate.set()
    await settle(gnome)
    assert not gnome.session.started and gnome.orch._screen is None and gnome.errors() == []


async def test_a_session_given_up_while_the_system_asks_is_closed(monkeypatch):
    asking, closed = asyncio.Event(), []

    class Portal:
        async def connect(self):
            async def call(message):
                closed.append(message.path)

            return type("Bus", (), {"call": staticmethod(call)})

        def new_token(self, prefix):
            return prefix

        async def request(self, interface, member, *_):
            if member == "Start":
                asking.set()
                await asyncio.Event().wait()
            return {"session_handle": "/session"}

    async def unlocked(conn):
        return False

    monkeypatch.setattr("deskpilot.platform.gnome_wayland.portal_session.screen_locked", unlocked)
    session = RemoteDesktopSession(Portal())
    starting = asyncio.create_task(session.start())
    await asking.wait()
    starting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await starting
    assert closed == ["/session"] and not session.started


async def test_a_closed_session_has_no_stream():
    class Portal:
        async def connect(self):
            raise OSError("gone")

    session = RemoteDesktopSession(Portal())
    session.session_handle, session.streams = "/session", [StreamInfo(7, (10, 10), (0, 0))]
    await session.close()
    with pytest.raises(PlatformError):
        session.stream()


# ---------------------------------------------------------------- macOS and Windows

async def test_off_at_the_start_asks_for_nothing(desktop, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ProfileStore, "load", lambda self: Profile(ready=True, see_screen=False))
    app, model, running = await desktop("darwin", Access())
    assert not app.popup.permission.isVisible()
    app.popup.screen_button.click()
    await asyncio.sleep(0.05)
    assert app.popup.permission.isVisible()
    app.popup.permission.button.click()
    assert app.orch._screen is not None
    app.popup.screen_button.click()
    await asyncio.sleep(0.05)
    assert app.orch._screen is None and not app.popup.permission.isVisible()
    app._quit.set()
    await running


async def test_the_setup_window_does_not_turn_it_on_again(desktop, monkeypatch):  # noqa: F811
    app, _, running = await desktop("darwin", Access(allowed=True))

    async def installed():
        return []

    app.engine.installed = installed
    app._open_setup("who")
    async with asyncio.timeout(10):
        while app._setup_window is None:
            await asyncio.sleep(0.01)
    window = app._setup_window
    app.popup.screen_button.click()
    window.companions["leo"].click()
    window.close()
    await asyncio.sleep(0.05)
    assert app.profile.companion == "leo" and not app.profile.see_screen
    assert not app.popup._sees and app.orch._screen is None
    app._quit.set()
    await running

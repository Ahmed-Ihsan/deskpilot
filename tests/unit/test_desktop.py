"""macOS and Windows, with the parts of those systems replaced: permission, picture, front application."""

import asyncio
import json
import subprocess
import sys

import pytest
from PIL import Image
from test_agents import HAIKU, FakeAgents, ask
from test_orchestrator import FakeModel, make

import deskpilot.app as app_module
from deskpilot import ipc
from deskpilot.profile import Profile
from deskpilot.config import Config
from deskpilot.events import ShareProposed, StopIntent, TextIntent
from deskpilot.platform.base import PermissionDenied, PlatformError, WindowInfo
from deskpilot.platform.desktop import DesktopScreen, FrontAppText, FrontAppWatcher
from deskpilot.platform.desktop.screen import FrontApp
from deskpilot.platform.desktop.windows import WindowsFrontApp, WindowsScreenAccess


class Access:
    def __init__(self, allowed=False, gives=True):
        self.allowed, self.gives, self.asked, self.needs_restart = allowed, gives, 0, not gives

    def granted(self):
        return self.allowed

    def request(self):
        self.asked += 1
        self.allowed = self.gives


class Front(FrontApp):
    window = WindowInfo("Safari", "")

    def read(self):
        if self.window is None:
            raise OSError("gone")
        return self.window


def picture():
    return Image.new("RGB", (200, 100), "white")


async def test_no_picture_is_taken_without_permission():
    taken = []
    access = Access()
    screen = DesktopScreen(access, lambda: (100, 50), lambda: taken.append(1) or picture())
    with pytest.raises(PermissionDenied):
        await screen.grab()
    assert taken == []
    access.allowed = True
    frame = await screen.grab()
    assert frame.image.size == (200, 100) and frame.logical_size == (100, 50)  # a Retina display


async def test_a_failed_capture_is_a_platform_error():
    def broken():
        raise OSError("could not create image from display")

    with pytest.raises(PlatformError, match="could not create"):
        await DesktopScreen(Access(True), lambda: (0, 0), broken).grab()


def test_windows_remembers_the_permission(tmp_path):
    access = WindowsScreenAccess(tmp_path / "state" / "screen_allowed")
    assert not access.granted()
    access.request()
    assert WindowsScreenAccess(tmp_path / "state" / "screen_allowed").granted()


async def test_the_name_of_the_front_application_is_enough_to_protect_password_managers():
    for name in ("Bitwarden", "com.apple.Passwords", "1Password", "SystemSettings", "com.apple.systempreferences"):
        h = make(model=FakeModel(), ui_tree=FrontAppText())
        h.orch._agents = agents = FakeAgents()
        h.orch.set_window_hint(name)
        assert await ask(h, "what is it?") == 0 and agents.requests == []
    h.orch.set_window_hint("Safari")
    await ask(h, "what is it?")
    assert h.of(ShareProposed)[-1].attach_screen and len(agents.requests) == 1


async def test_the_watcher_tells_changes_only():
    front, seen = Front(), []
    task = asyncio.create_task(FrontAppWatcher(front, seen.append, every=0.001).run())
    await asyncio.sleep(0.02)
    front.window = None
    await asyncio.sleep(0.02)
    task.cancel()
    assert seen == [WindowInfo("Safari", ""), None]


# ---------------------------------------------------------------- the whole app

@pytest.fixture
def desktop(monkeypatch, tmp_path):
    """Starts the app as on another system; returns what it has to be tested with."""
    import deskpilot.platform.desktop as desktop_package

    for name in ("XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR"):
        monkeypatch.setenv(name, str(tmp_path / name))
        (tmp_path / name).mkdir()
    monkeypatch.setattr(desktop_package, "front_app", Front)
    # The tests read English words, whatever the language of the computer that runs them.
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    monkeypatch.setattr("deskpilot.ui.strings._keyboard_layouts", lambda: "")
    model = FakeModel()

    async def nothing():
        return None

    model.health = model.aclose = nothing
    monkeypatch.setattr("deskpilot.headless.make_gateway", lambda cfg: model)
    monkeypatch.setattr("deskpilot.platform.desktop.screen.ImageGrab.grab", picture)
    monkeypatch.setattr(DesktopScreen.__init__, "__defaults__", (picture,))

    class NoEngine:
        """Nothing on the computer that runs the tests may be started."""

        def __init__(self, *_):
            pass

        async def start(self):
            return False

        async def aclose(self):
            return None

    monkeypatch.setattr("deskpilot.setup.engine.Engine", NoEngine)
    monkeypatch.setattr("deskpilot.profile.ProfileStore.load", lambda self: Profile(ready=True))
    model.use_models = lambda *names: None

    async def start(system, access):
        monkeypatch.setattr(app_module, "SYSTEM", system)
        monkeypatch.setattr(desktop_package, "screen_access", lambda state: access)
        app = app_module.DeskPilotApp(Config())
        running = asyncio.create_task(app.run())
        async with asyncio.timeout(10):
            while getattr(app, "popup", None) is None or not app.popup.isVisible():
                await asyncio.sleep(0.01)
        return app, model, running

    return start


@pytest.mark.parametrize("system", ["darwin", "win32"])
async def test_the_app_asks_first_and_then_sees_the_screen(desktop, system):
    app, model, running = await desktop(system, Access())
    popup = app.popup
    assert popup.permission.isVisible() and popup.mode_button.isHidden()
    await app.orch.handle(TextIntent("what is this?"))
    await app.orch.wait_idle()
    assert "images" not in model.chat_messages[-1][-1]  # not allowed yet

    popup.permission.button.click()
    assert app.access.asked == 1 and popup.permission.isHidden()
    await app.orch.handle(TextIntent("and now?"))
    await app.orch.wait_idle()
    assert model.chat_messages[-1][-1]["images"]
    app._quit.set()
    assert await running == 0


async def test_the_off_button_ends_the_app(desktop):
    app, _, running = await desktop("darwin", Access())
    app.popup.off_button.click()
    async with asyncio.timeout(10):
        assert await running == 0


async def test_macos_needs_a_restart_after_the_switch_in_its_settings(desktop):
    app, _, running = await desktop("darwin", Access(gives=False))
    app.popup.permission.button.click()
    assert app.popup.permission.isVisible() and "start it again" in app.popup.permission.words.text()
    app._quit.set()
    await running


async def test_reopening_from_the_tray_knows_the_application_used_meanwhile(desktop):
    app, _, running = await desktop("win32", Access(allowed=True))
    app.orch._agents = agents = FakeAgents()
    app.windows.window = WindowInfo("notepad", "todo")
    await asyncio.sleep(0.7)
    app.toggle()  # hidden, and the user turns to a password manager
    app.windows.window = WindowInfo("KeePass", "")
    await asyncio.sleep(0.7)
    app.windows.window = WindowInfo("deskpilot", "")  # its own menu is in front at the click
    app.toggle()
    await app.orch.handle(TextIntent("what is it?", agent=HAIKU))
    for _ in range(100):  # until it is refused, or waits for consent
        await asyncio.sleep(0.01)
        if app.orch._approval is not None:
            break
    waits_for_consent = app.orch._approval is not None
    await app.orch.handle(StopIntent())
    await app.orch.wait_idle()
    app._quit.set()
    await running
    assert not waits_for_consent and agents.requests == []


@pytest.mark.parametrize("window_class,expected", [
    ("Shell_TrayWnd", "deskpilot"), ("NotifyIconOverflowWindow", "deskpilot"),
    ("TopLevelWindowsOverflowXamlIsland", "deskpilot"), ("CabinetWClass", "explorer"),
])
def test_the_windows_taskbar_is_not_somewhere_the_user_went(window_class, expected):
    class User:
        def GetForegroundWindow(self):
            return 1

        def GetClassNameW(self, window, buffer, size):
            buffer.value = window_class

        def GetWindowThreadProcessId(self, window, pid):
            pid._obj.value = 4

        def GetWindowTextW(self, window, buffer, size):
            buffer.value = ""

    front = WindowsFrontApp()
    front._api = (User(), None)
    front._program = lambda pid: "explorer"
    assert front.read().app == expected


# ---------------------------------------------------------------- Windows without Windows

def test_nothing_of_linux_is_needed_to_start():
    code = """
import asyncio, sys, qasync, sounddevice, psutil, httpx, pydantic, PIL.ImageGrab
import PySide6.QtWidgets, PySide6.QtSvg, sqlite3, wave
class Missing:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in ("dbus_fast", "fcntl", "grp", "termios"):
            raise ImportError(name)
sys.meta_path.insert(0, Missing())
sys.platform = "win32"
import os
del os.sysconf, os.getuid, os.killpg, os.fchmod
import deskpilot.app, deskpilot.headless, deskpilot.ipc, deskpilot.ui.popup, deskpilot.audio.capture
import deskpilot.platform.desktop.windows, deskpilot.platform.psutil_system, deskpilot.platform.read_documents
assert deskpilot.platform.SYSTEM == "win32" and not deskpilot.ipc._UNIX
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={**__import__("os").environ,
                          "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr[-1500:]


async def test_the_control_port_needs_the_secret(monkeypatch, tmp_path):
    monkeypatch.setattr(ipc, "_UNIX", False)
    door, calls = tmp_path / "state" / "control.json", []
    with pytest.raises(ipc.NotRunning):
        await ipc.send_command("ping", door)
    async with ipc.ControlServer({"toggle": lambda: calls.append(1)}, door):
        assert await ipc.send_command("toggle", door) == "ok"
        assert await asyncio.to_thread(ipc.send_command_sync, "toggle", door) == "ok"
        assert calls == [1, 1] and door.stat().st_mode & 0o077 == 0
        with pytest.raises(ipc.AlreadyRunning):
            await ipc.ControlServer({}, door).start()
        data = json.loads(door.read_text())
        for line in (b"toggle\n", b"0" * 32 + b" toggle\n"):
            reader, writer = await asyncio.open_connection("127.0.0.1", data["port"])
            writer.write(line)
            assert await reader.readline() == b"error not allowed\n"
            writer.close()
    assert calls == [1, 1] and not door.exists()
    door.write_text(json.dumps(data))  # left behind by a crash
    async with ipc.ControlServer({}, door):
        assert await ipc.send_command("ping", door) == "ok"


async def test_the_state_of_the_computer_through_psutil():
    from deskpilot.platform.psutil_system import PsutilSystemMonitor

    status = await PsutilSystemMonitor().read()
    assert 0 <= status.cpu <= 100 and 0 < status.memory_used < status.memory_total and status.apps


async def test_quitting_stops_the_web_search(desktop, monkeypatch):
    app, _, running = await desktop("darwin", Access())
    did = []

    async def run(*argv):
        did.append(argv[1])
        return 0, ""

    async def ready():
        return True

    monkeypatch.setattr(app.web, "_run", run)
    monkeypatch.setattr(app.web, "_ready", ready)
    monkeypatch.setattr(app.web, "_which", lambda name: f"/usr/bin/{name}")
    await app.web.start()
    app._web_is_ready()
    assert app.profile.web
    app.popup.off_button.click()
    async with asyncio.timeout(10):
        assert await running == 0
    assert did == ["rm", "run", "rm"]


@pytest.mark.parametrize("web", [True, False])
async def test_a_start_removes_what_a_crash_left_running(desktop, monkeypatch, web):
    cleaned = []

    async def clean_up(self):
        cleaned.append(True)

    monkeypatch.setattr("deskpilot.platform.searxng.SearxNG.clean_up", clean_up)
    monkeypatch.setattr("deskpilot.profile.ProfileStore.load", lambda self: Profile(ready=True, web=web))
    app, _, running = await desktop("darwin", Access())
    app.popup.off_button.click()
    async with asyncio.timeout(10):
        assert await running == 0
    assert cleaned == [True] * web

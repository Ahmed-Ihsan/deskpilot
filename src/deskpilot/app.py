"""The popup app: wires UI, core and the GNOME/Wayland platform together."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import subprocess
import sys
import time
from dataclasses import replace

from deskpilot.config import Config, RestoreTokenStore, state_dir
from deskpilot.platform import SYSTEM
from deskpilot.platform.base import OWN_WINDOW_APPS

log = logging.getLogger(__name__)


def run_gui(cfg: Config) -> int:
    # Mutter honours stay-on-top and placement only for X11 windows (HLD §4.1).
    if cfg.ui.force_xcb and os.environ.get("XDG_SESSION_TYPE") == "wayland":
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")

    import qasync
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("DeskPilot")
    app.setDesktopFileName("io.github.deskpilot")
    app.setQuitOnLastWindowClosed(False)
    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)
    with loop:
        return loop.run_until_complete(DeskPilotApp(cfg).run())


def keyboard_repeat_delay() -> float:
    """GNOME's initial key-repeat delay in seconds (0.5 if unknown)."""
    try:
        out = subprocess.run(
            ["gsettings", "get", "org.gnome.desktop.peripherals.keyboard", "delay"],
            capture_output=True, text=True, timeout=2,
        ).stdout.split()
        return int(out[-1]) / 1000 if out else 0.5
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.5


class DeskPilotApp:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self._quit = asyncio.Event()
        self._tasks: set[asyncio.Task] = set()

    def _spawn(self, coro) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def run(self) -> int:
        from deskpilot.audit import AuditLog
        from deskpilot.core.documents import Library
        from deskpilot.core.vectors import VectorStore
        from deskpilot.core.web_sources import WebSources
        from deskpilot.core.orchestrator import Orchestrator
        from deskpilot.core.suhail import DiaryStore
        from deskpilot.events import ErrorEvent, EventBus
        from deskpilot.headless import make_agents, make_gateway, make_limits, make_memory, make_policy
        from deskpilot.ipc import AlreadyRunning, ControlServer
        from deskpilot.platform.audio_file import read_audio
        from deskpilot.platform.read_documents import picture_of_page, read_document
        from deskpilot.platform.searxng import SearxNG
        from deskpilot.platform.web_fetch import WebFetcher
        from deskpilot.profile import ProfileStore, apply
        from deskpilot.setup.engine import Engine
        from deskpilot.ui.popup import Popup

        self.bus = EventBus()
        self._own_cfg = self.cfg  # without the choices made in the window
        self.profiles = ProfileStore(state_dir() / "profile.json")
        self.profile = self.profiles.load()
        self.cfg = apply(self.profile, self._own_cfg)
        self.gateway = make_gateway(self.cfg)
        self.engine = Engine(state_dir(), self.cfg.model.host)
        self.web = SearxNG(state_dir() / "web-search", self.cfg.web.port)
        web_folder = state_dir() / "web"
        self._setup_window = None
        self._phone_window = None
        self.popup: Popup | None = None
        self._portal_lock = asyncio.Lock()
        ui_tree, monitor = self._make_platform()
        self.orch = Orchestrator(
            self.bus, self.gateway, make_policy(self.cfg), AuditLog(),
            limits=make_limits(self.cfg),
            exclusion=lambda: self.popup.capture_exclusion() if self.popup else [],
            before_act=self._hide_popup,
            after_act=self._restore_popup,
            ensure_platform=self._open_portal if SYSTEM == "linux" else None,
            windows=self.windows,
            memory=make_memory(self.cfg),
            agents=make_agents(self.cfg),
            diary=DiaryStore(state_dir() / "luna.json"),  # shared: Luna and Leo collect together
            read_audio=read_audio,
            system=monitor(),
            library=Library(state_dir() / "library",
                            VectorStore(state_dir() / "library" / "vectors.db", self.cfg.documents.embed_model),
                            web_folder),
            web=WebSources(self.web, WebFetcher(web_folder).fetch, self.profile.web, self._web_is_ready),
            read_document=read_document,
            picture_of_page=picture_of_page,
            ui_tree=ui_tree,
        )
        self.phones = self._make_phones()
        control = ControlServer({"toggle": self.toggle, "stop": self.stop, "quit": self._quit.set})
        try:
            await control.start()
        except AlreadyRunning:
            log.error("DeskPilot is already running; use `deskpilot toggle`")
            return 1

        await self.orch.allow_looking(self.profile.see_screen)
        if not self.profile.ready:
            await self._first_start()
        self._use_profile()
        self._make_popup()
        await self._start_engine()
        await self._check_model(ErrorEvent)
        self.orch.study_documents()  # what an earlier run did not finish
        if self.profile.web:
            self._spawn(self.web.clean_up())
        if SYSTEM == "linux":
            self._spawn(self._start_platform(ErrorEvent))
        else:
            self._start_desktop()
        self.toggle()
        await self.phones.resume()
        if self.cfg.computer.alerts:
            self._spawn(self._watch_computer(monitor()))
        try:
            await self._quit.wait()
        finally:
            await self.phones.close()
            await self.orch.stop()
            await self.orch.stop_studying()
            for task in list(self._tasks):
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
            await control.close()
            if SYSTEM == "linux":
                await self.session.close()
                await self.conn.close()
            await self.web.close()
            await self.gateway.aclose()
            await self.engine.aclose()
        return 0

    # ------------------------------------------------------------ choices of the user

    def _use_profile(self) -> None:
        """Bring the core in line with what the user chose."""
        from deskpilot.core.specialties import persona
        from deskpilot.profile import apply
        from deskpilot.ui.strings import detect_language

        self.cfg = apply(self.profile, self._own_cfg)
        self.gateway.use_models(self.cfg.model.name, self.cfg.voice.model)
        self.orch.address, self.orch.companion = self.profile.address, self.profile.voice
        self.orch.language = detect_language(self.cfg.ui.language)
        self.orch.persona = persona(self.profile.pack, self.profile.address)

    def _make_popup(self) -> None:
        from deskpilot.audio.capture import PushToTalkRecorder
        from deskpilot.headless import agent_targets
        from deskpilot.ui.place import WindowPlace
        from deskpilot.ui.popup import Popup
        from deskpilot.ui.strings import detect_language

        old, choice = self.popup, self.profile
        popup = self.popup = Popup(
            self.bus, self._send_intent, PushToTalkRecorder() if self._hears() else None, agents=agent_targets(self.cfg),
            language=detect_language(self.cfg.ui.language), opacity=self.cfg.ui.opacity,
            place=WindowPlace(state_dir() / "window.json"), companion=self.cfg.ui.companion, can_control=SYSTEM == "linux",
            who=choice.companion, address=choice.address, pack=choice.pack, custom=choice.custom,
            sees=choice.see_screen, web_ready=choice.web)
        popup.hide_requested.connect(self.toggle)
        popup.quit_requested.connect(self._quit.set)
        popup.screen_allowed.connect(self._allow_screen)
        popup.seeing_changed.connect(self._change_seeing)
        popup.pack_chosen.connect(self._change_pack)
        popup.pack_removed.connect(self._remove_pack)
        popup.pack_wanted.connect(lambda: self._open_setup("pack"))
        popup.setup_wanted.connect(lambda: self._open_setup("who"))
        popup.phones_wanted.connect(self._open_phones)
        self.orch.publish_library()
        if old is not None:
            old.hide()
            old.deleteLater()
            if getattr(self, "_tray", None) is not None:
                self._tray.hide()
                self._make_tray()
            if SYSTEM != "linux" and choice.see_screen and not self.access.granted():
                popup.ask_for_screen(True)
            self.toggle()

    def _hears(self) -> bool:
        """The smallest model cannot hear, so there is no microphone with it."""
        from deskpilot.setup.plan import hears_speech

        chosen = self.profile.voice_model
        return not chosen or self.cfg.voice.model != chosen or hears_speech(chosen)

    # ------------------------------------------------------------ phones

    def _make_phones(self):
        import socket
        from importlib.metadata import PackageNotFoundError, version

        from deskpilot.phone.access import PhoneAccess

        try:
            own_version = version("deskpilot")
        except PackageNotFoundError:  # the packaged program
            own_version = ""
        return PhoneAccess(state_dir() / "phone", self.orch, self.cfg.phone.port, computer=socket.gethostname(),
                           hears=self._hears, version=own_version, changed=self._show_phones)

    def _open_phones(self) -> None:
        from deskpilot.ui.phone_window import PhoneWindow
        from deskpilot.ui.strings import detect_language

        if self._phone_window is None:
            window = self._phone_window = PhoneWindow(
                detect_language(self.cfg.ui.language), self.profile.address, self.profile.companion)
            window.switched.connect(lambda on: self._spawn(self._change_phones(self.phones.switch(on))))
            window.removed.connect(lambda phone: self._spawn(self._change_phones(self.phones.remove(phone))))
            window.code_wanted.connect(self._show_phones)
            window.closed.connect(self._close_phones)
            self._show_phones()
        self._phone_window.show()
        self._phone_window.raise_()
        self._phone_window.activateWindow()

    async def _change_phones(self, change) -> None:
        await change
        self._show_phones()

    def _show_phones(self) -> None:
        """Bring the open window up to date, with a fresh code."""
        if self._phone_window is not None:
            self._phone_window.show_state(
                self.phones.running, self.phones.phones, self.phones.new_link(), self.phones.problem)

    def _close_phones(self) -> None:
        window, self._phone_window = self._phone_window, None
        self.phones.end_link()
        if window is not None:
            window.deleteLater()

    def _change_pack(self, pack_id: str) -> None:
        self._keep(replace(self.profile, specialty=pack_id))

    def _remove_pack(self, pack_id: str) -> None:
        self._keep(self.profile.without_pack(pack_id))

    def _web_is_ready(self) -> None:
        self.profile = replace(self.profile, web=True)
        self.profiles.save(self.profile)

    def _change_seeing(self, on: bool) -> None:
        """The eye in the window. Other choices are not touched, so the window stays as it is."""
        self.profile = replace(self.profile, see_screen=on)
        self.profiles.save(self.profile)
        self._spawn(self._apply_seeing())

    async def _apply_seeing(self) -> None:
        """Open or close the way to the screen. The choice is read again: it may have changed meanwhile."""
        await self.orch.allow_looking(self.profile.see_screen)
        if SYSTEM == "linux":
            await (self._open_portal() if self.profile.see_screen else self._close_portal())
        elif self.profile.see_screen:
            self._see_or_ask()

    def _keep(self, profile) -> None:
        """Save new choices. A new window is only needed when its language, words or colours change."""
        before, self.profile = self.profile, profile
        self.profiles.save(profile)
        self._use_profile()
        if self.popup is None:
            return
        looks = [(p.companion, p.address, p.language, p.voice_model) for p in (before, profile)]
        if looks[0] != looks[1]:
            self._make_popup()
        else:
            self.popup.set_pack(profile.pack, profile.custom)

    # ------------------------------------------------------------ first start

    async def _start_engine(self) -> None:
        """Start the engine if it is on this computer; the window says so if it is not."""
        from deskpilot.setup.engine import SetupError

        try:
            await self.engine.start()
        except SetupError as exc:
            log.warning("the models cannot run: %s", exc)

    async def _first_start(self) -> None:
        """Ask who, what for, and prepare the models. Closing the window goes on with what was chosen so far."""
        done = asyncio.Event()
        await self._show_setup("who", done)
        waits = [asyncio.ensure_future(event.wait()) for event in (done, self._quit)]
        await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        for wait in waits:
            wait.cancel()

    def _open_setup(self, page: str) -> None:
        if self._setup_window is None:
            self._spawn(self._show_setup(page, asyncio.Event()))

    def _plan_for(self, machine, installed):
        """The plan for a profile, with the models that the user's own configuration names."""
        from deskpilot.config import ModelConfig, VoiceConfig
        from deskpilot.setup.plan import make_plan

        own = self._own_cfg

        def plan_for(profile):
            plan = make_plan(machine, profile.pack.special_model, installed)
            return replace(
                plan, embed_model=own.documents.embed_model,
                model=own.model.name if own.model.name != ModelConfig().name else plan.model,
                voice_model=own.voice.model if own.voice.model != VoiceConfig().model else plan.voice_model)

        return plan_for

    async def _show_setup(self, page: str, done: asyncio.Event) -> None:
        from deskpilot.setup.engine import SetupError
        from deskpilot.setup.plan import look_at_machine
        from deskpilot.ui.setup_window import SetupWindow
        from deskpilot.ui.strings import detect_language

        await self._start_engine()
        installed = []
        with contextlib.suppress(SetupError):
            installed = await self.engine.installed()
        machine = look_at_machine()
        plan_for = self._plan_for(machine, installed)

        def keep(profile) -> None:
            # Both can have changed while this window was open; they are not among its questions.
            self._keep(replace(profile, see_screen=self.profile.see_screen, web=self.profile.web))

        window = self._setup_window = SetupWindow(
            self.profile, detect_language(self.cfg.ui.language), machine, plan_for, installed, page)
        offered = window.profile
        work: set[asyncio.Task] = set()

        def begin(coro) -> None:
            task = asyncio.ensure_future(coro)
            work.add(task)
            task.add_done_callback(work.discard)

        def close() -> None:
            for task in list(work):
                task.cancel()
            if window.profile not in (offered, self.profile):  # closed early, with something chosen
                keep(window.profile)
            self._setup_window = None
            window.deleteLater()
            done.set()

        window.prepare_wanted.connect(lambda profile, words: begin(self._prepare(window, plan_for(profile), machine, words)))
        window.pack_wanted.connect(lambda words: begin(self._write_pack(window, words)))
        window.finished.connect(lambda profile: (keep(profile), window.close()))
        window.closed.connect(close)
        window.show()
        window.raise_()
        window.activateWindow()

    async def _prepare(self, window, plan, machine, words: str) -> None:
        from deskpilot.setup.engine import SetupError
        from deskpilot.setup.installer import Installer

        installer = Installer(self.engine, plan, machine, window.show_parts, window.show_problem)
        try:
            await installer.run()
        except SetupError as exc:
            log.warning("setup: %s: %s", exc.kind, exc)
            window.show_problem(exc.kind, str(exc) if exc.kind == "disk" else "")
            return
        window.profile = replace(window.profile, model=plan.model, voice_model=plan.voice_model)
        self.gateway.use_models(plan.model, plan.voice_model)
        if words:
            window.ask_about_pack(words)
        else:
            window.show_ready()

    async def _write_pack(self, window, words: str) -> None:
        from deskpilot.core.ports import ModelError
        from deskpilot.core.specialties import build_pack

        try:
            window.show_pack(await build_pack(words, self.gateway, [pack.id for pack in self.profile.custom]))
        except ModelError as exc:
            log.warning("could not write the specialty: %s", exc)
            window.show_pack(None)

    def _make_platform(self):
        """(source of window text, class that reads the computer's state) for this system."""
        if SYSTEM == "linux":
            from deskpilot.platform.gnome_wayland.atspi_tree import AtspiUiTree
            from deskpilot.platform.gnome_wayland.portal import PortalConnection
            from deskpilot.platform.gnome_wayland.portal_session import RemoteDesktopSession
            from deskpilot.platform.gnome_wayland.windows import AtspiWindowSource
            from deskpilot.platform.linux_system import LinuxSystemMonitor

            self.conn = PortalConnection()
            self.session = RemoteDesktopSession(self.conn, RestoreTokenStore())
            self.windows = AtspiWindowSource() if AtspiWindowSource.available() else None
            return AtspiUiTree() if AtspiUiTree.available() else None, LinuxSystemMonitor
        from deskpilot.platform.desktop import FrontAppText, front_app, screen_access
        from deskpilot.platform.psutil_system import PsutilSystemMonitor

        self.access = screen_access(state_dir())
        self.windows = front_app()
        return FrontAppText(), PsutilSystemMonitor

    # ------------------------------------------------------------ macOS and Windows

    def _start_desktop(self) -> None:
        """See the screen if that is allowed already, else ask; and a menu, as there is no global shortcut."""
        self._make_tray()
        if self.profile.see_screen:
            self._see_or_ask()

    def _see_or_ask(self) -> None:
        if self.access.granted():
            self._see_screen()
        else:
            assert self.popup is not None
            self.popup.ask_for_screen(True)

    def _see_screen(self) -> None:
        from PySide6.QtGui import QGuiApplication

        from deskpilot.platform.desktop import DesktopScreen

        def size() -> tuple[int, int]:
            screen = QGuiApplication.primaryScreen()
            return (screen.geometry().width(), screen.geometry().height()) if screen is not None else (0, 0)

        self.orch.attach_platform(DesktopScreen(self.access, size), None)

    def _allow_screen(self) -> None:
        """The user pressed Allow."""
        assert self.popup is not None
        try:
            self.access.request()
        except OSError as exc:
            log.warning("could not ask for the screen: %s", exc)
        if self.access.granted():
            self._see_screen()
            self.popup.say_screen_is_ready()
        else:
            self.popup.ask_for_screen(True, waiting=True)

    def _make_tray(self) -> None:
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import QMenu, QSystemTrayIcon

        from deskpilot.ui.strings import detect_language, translator
        from deskpilot.ui.theme import icon

        assert self.popup is not None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        t = translator(detect_language(self.cfg.ui.language), self.profile.address, self.profile.voice)
        picture = QIcon(self.popup.companion.grab()) if self.popup.companion is not None else icon("screen")
        menu = QMenu(self.popup)
        menu.addAction(t("tray_show")).triggered.connect(self.toggle)
        menu.addAction(t("quit")).triggered.connect(self._quit.set)
        self._tray = QSystemTrayIcon(picture, self.popup)
        self._tray.setToolTip("DeskPilot")
        self._tray.setContextMenu(menu)
        self._tray.show()

    # ------------------------------------------------------------ warnings

    #: Seconds between looks at the computer in the background.
    WATCH_SECONDS = 20.0

    async def _watch_computer(self, monitor) -> None:
        """Warn once, early, when memory or disk fill up, the battery runs out or it gets too hot."""
        from deskpilot.core.system_alerts import Watchman

        watchman = Watchman()
        while True:
            await asyncio.sleep(self.WATCH_SECONDS)
            try:
                found = watchman.check(await monitor.read(with_gpu=False), time.monotonic())
            except Exception:  # noqa: BLE001 - a bad reading must not end the watch
                log.exception("could not check the computer")
                continue
            if found is not None:
                self._spawn(self._warn(found))

    async def _warn(self, finding) -> None:
        """In the window if the user has it open, else as a desktop notification."""
        from deskpilot.events import ComputerAlert
        from deskpilot.platform.notify import notify
        from deskpilot.ui.strings import detect_language, translator
        from deskpilot.ui.widgets import phrase

        assert self.popup is not None
        log.info("warning about %s: %.0f", finding.kind, finding.value)
        self.bus.publish(ComputerAlert(finding))
        if self.popup.isVisible():
            return
        t = translator(detect_language(self.cfg.ui.language), self.profile.address, self.profile.voice)
        if await notify(t("alert_title"), f"{phrase(finding, t)}. {t(f'advice_{finding.kind}')}", t("alert_open")):
            if not self.popup.isVisible():
                self.toggle()
            self.popup.show_computer()

    # ------------------------------------------------------------ actions

    def _send_intent(self, intent) -> None:
        self._spawn(self.orch.handle(intent))

    def toggle(self) -> None:
        """CLI `deskpilot toggle`: show/hide only."""
        if self.popup is None:  # the first start is still open
            return
        if not self.popup.isVisible():
            self._remember_window()
        self.popup.toggle()
        self._watch_windows(self.popup.isVisible())
        log.info("popup toggled: %s", "shown" if self.popup.isVisible() else "hidden")
        if self.popup.isVisible():
            self._spawn(self.orch.preload())

    def _remember_window(self) -> None:
        """Read the window in front before the popup takes focus (hint for the UI tree)."""
        windows = getattr(self, "windows", None)
        if windows is None:
            return
        self._front_window_changed(windows.active_window_blocking())

    def _front_window_changed(self, window) -> None:
        """Point the UI tree at the window the user is in; forget it when it is unknown."""
        if window is None:
            if self.popup is not None and self.popup.isActiveWindow():
                return  # the popup itself has focus: the user did not go anywhere
            self.orch.set_window_hint(None)
        elif window.app.lower() not in OWN_WINDOW_APPS:
            self.orch.set_window_hint(window.app, window.title)
            if self.popup is not None and self.popup.isVisible():  # not every switch of the day
                log.info("window in front: %s", window.app)

    def _watch_windows(self, visible: bool) -> None:
        """Follow window switches: on GNOME while the popup is open, and only then.

        On macOS and Windows also while it is hidden. It is opened again from its own icon, and at
        that moment the application the user was in can no longer be told.
        """
        watcher = getattr(self, "_window_watch", None)
        if watcher is not None:
            watcher.cancel()
            self._window_watch = None
        if (not visible and SYSTEM == "linux") or getattr(self, "windows", None) is None:
            return
        self._window_watch = asyncio.ensure_future(self._window_watcher().run())
        self._tasks.add(self._window_watch)
        self._window_watch.add_done_callback(self._tasks.discard)

    def _window_watcher(self):
        if SYSTEM != "linux":
            from deskpilot.platform.desktop import FrontAppWatcher

            return FrontAppWatcher(self.windows, self._front_window_changed)
        from deskpilot.platform.gnome_wayland.atspi_tree import SKIP_APPS
        from deskpilot.platform.gnome_wayland.windows import FrontWindowWatcher

        return FrontWindowWatcher(self._front_window_changed, SKIP_APPS)

    #: A press held at least this long is push-to-talk; a shorter tap toggles listening.
    HOLD_SECONDS = 0.4
    #: GNOME repeats Activated while the keys are held (after the keyboard's initial repeat
    #: delay, 500 ms by default, then every ~30 ms) and on GNOME 50 sends no Deactivated.
    #: Activations closer than this are key repeats, and the release is detected when
    #: activations stop for this long. Both must exceed the initial repeat delay.
    REPEAT_GAP = keyboard_repeat_delay() + 0.15
    RELEASE_GAP = REPEAT_GAP

    def hotkey_pressed(self) -> None:
        """Toggle shortcut (HLD §5.1): open the popup and start listening.

        Hold-and-release sends the audio; a short tap keeps listening until a second press.
        """
        assert self.popup is not None
        now = time.monotonic()
        last = getattr(self, "_last_activation", None)
        self._last_activation = now
        if last is not None and now - last < self.REPEAT_GAP:
            self._arm_release_check()  # key repeat while held
            return
        if self.popup.is_listening:
            log.info("hotkey: second press, sending audio")
            self.popup.stop_listening()
            return
        if not self.popup.isVisible():
            self.toggle()
        if self.popup.start_listening():
            self._pressed_at = now
            log.info("hotkey: listening")
            self._arm_release_check()
        else:
            log.info("hotkey: microphone unavailable, popup shown for typing")

    def _arm_release_check(self) -> None:
        handle = getattr(self, "_release_timer", None)
        if handle is not None:
            handle.cancel()
        self._release_timer = asyncio.get_event_loop().call_later(self.RELEASE_GAP, self._check_released)

    def _check_released(self) -> None:
        self._release_timer = None
        last = getattr(self, "_last_activation", 0.0)
        if time.monotonic() - last >= self.RELEASE_GAP - 0.01:
            self.hotkey_released(at=last)

    def hotkey_released(self, at: float | None = None) -> None:
        """Release (portal Deactivated, or repeats stopped): send if it was a real hold."""
        assert self.popup is not None
        end = at if at is not None else time.monotonic()
        held = end - getattr(self, "_pressed_at", end)
        if self.popup.is_listening and held >= self.HOLD_SECONDS:
            log.info("hotkey: released after %.1fs, sending audio", held)
            self.popup.stop_listening()

    async def stop(self) -> None:
        log.info("kill switch")
        await self.orch.stop()

    async def _hide_popup(self) -> None:
        """Before an action: the popup must not keep focus or be under the click."""
        assert self.popup is not None
        if self.popup.hide_for_action():
            await asyncio.sleep(0.15)  # let the compositor unmap it before the portal event

    async def _restore_popup(self) -> None:
        assert self.popup is not None
        self.popup.restore_after_action()

    # ------------------------------------------------------------ startup

    async def _check_model(self, ErrorEvent) -> None:  # noqa: N803
        from deskpilot.core.ports import ModelMissing, OllamaUnavailable

        try:
            await self.gateway.health()
        except OllamaUnavailable as exc:
            self.bus.publish(ErrorEvent("ollama_down", str(exc)))
        except ModelMissing as exc:
            self.bus.publish(ErrorEvent("model_missing", str(exc)))

    async def _start_platform(self, ErrorEvent) -> None:  # noqa: N803
        """Portal session (capture + input) and global shortcuts. Failures degrade, never crash."""
        from deskpilot.platform.gnome_wayland.shortcuts import PortalHotkeySource

        # Both may wait on a GNOME dialog, so neither blocks the other.
        self._spawn(self._open_portal())

        try:
            hotkeys = PortalHotkeySource(self.conn, self.cfg.hotkeys.toggle, self.cfg.hotkeys.stop)
            await hotkeys.start(self.hotkey_pressed, self.stop, self.hotkey_released)
        except Exception as exc:  # noqa: BLE001 - CLI fallback still works
            log.warning("global shortcuts unavailable (%s); bind `deskpilot toggle` in GNOME settings", exc)

    async def _open_portal(self) -> None:
        """Start the capture+input portal session; on failure stay in ask-only mode.

        Does nothing while the user has turned the look at the screen off, also if that happens
        while the system's dialog is open.

        Called at startup and again by agent mode while not yet granted (HLD §8:
        a refused or stale permission can be requested again).
        """
        from deskpilot.events import ErrorEvent
        from deskpilot.platform.base import PermissionDenied, PlatformError
        from deskpilot.platform.gnome_wayland.capture import PortalScreenSource
        from deskpilot.platform.gnome_wayland.input import PortalInputSink

        async with self._portal_lock:
            if not self.profile.see_screen:
                return
            try:
                await self.session.start()  # nothing happens if it is open already
            except PermissionDenied:
                if not self.profile.see_screen:
                    return
                self.bus.publish(ErrorEvent(
                    "portal_denied", "Permission refused, so I answer without seeing the screen / "
                    "رُفض الإذن، سأجيب من دون رؤية الشاشة"))
                return
            except PlatformError as exc:
                log.warning("screen capture unavailable: %s", exc)
                if not self.profile.see_screen:
                    return
                self.bus.publish(ErrorEvent("other", "I cannot see the screen on this computer, but I can answer other "
                                                     "questions / لا يمكنني رؤية الشاشة على هذا الجهاز، لكن أجيب عن غيرها"))
                return
            if not self.profile.see_screen:
                await self.session.close()
                return
            self.orch.attach_platform(PortalScreenSource(self.session), PortalInputSink(self.session))

    async def _close_portal(self) -> None:
        """End the session, so that the system no longer shows the screen as shared."""
        async with self._portal_lock:
            if not self.profile.see_screen:
                await self.session.close()

"""Hotkey push-to-talk logic in the app (HLD §5.1), with a fake popup."""

from __future__ import annotations

from deskpilot.app import DeskPilotApp
from deskpilot.config import Config


class FakePopup:
    def __init__(self, mic: bool = True) -> None:
        self.visible = False
        self.is_listening = False
        self.mic = mic
        self.sent = 0

    def isVisible(self) -> bool:  # noqa: N802 - Qt name
        return self.visible

    def toggle(self) -> None:
        self.visible = not self.visible

    def start_listening(self) -> bool:
        self.is_listening = self.mic
        return self.mic

    def stop_listening(self) -> None:
        if self.is_listening:
            self.is_listening = False
            self.sent += 1


def make(popup: FakePopup, clock: list[float], monkeypatch) -> DeskPilotApp:
    app = DeskPilotApp.__new__(DeskPilotApp)
    app.cfg = Config()
    app.popup = popup
    app.toggle = popup.toggle  # skip preload in the real toggle
    app._arm_release_check = lambda: None  # timers are driven by hand in these tests
    monkeypatch.setattr("deskpilot.app.time.monotonic", lambda: clock[0])
    return app


def test_press_opens_popup_and_listens_then_long_release_sends(monkeypatch):
    clock = [100.0]
    popup = FakePopup()
    app = make(popup, clock, monkeypatch)

    app.hotkey_pressed()
    assert popup.visible and popup.is_listening
    clock[0] += 1.0
    app.hotkey_released()
    assert popup.sent == 1 and not popup.is_listening


def test_short_tap_keeps_listening_until_second_press(monkeypatch):
    clock = [100.0]
    popup = FakePopup()
    app = make(popup, clock, monkeypatch)

    app.hotkey_pressed()
    clock[0] += 0.1
    app.hotkey_released()
    assert popup.is_listening and popup.sent == 0
    clock[0] += 2.0  # the user speaks, then presses again
    app.hotkey_pressed()
    assert popup.sent == 1 and popup.visible


def test_no_microphone_still_opens_popup_for_typing(monkeypatch):
    popup = FakePopup(mic=False)
    app = make(popup, [0.0], monkeypatch)

    app.hotkey_pressed()
    app.hotkey_released()
    assert popup.visible and popup.sent == 0


def test_key_repeats_while_held_are_ignored_and_release_sends(monkeypatch):
    clock = [100.0]
    popup = FakePopup()
    app = make(popup, clock, monkeypatch)

    app.hotkey_pressed()
    clock[0] += 0.5  # initial repeat delay
    app.hotkey_pressed()
    for _ in range(30):  # ~1.2 s of auto-repeat at 40 ms
        clock[0] += 0.04
        app.hotkey_pressed()
    assert popup.is_listening and popup.sent == 0
    clock[0] += app.RELEASE_GAP
    app._check_released()
    assert popup.sent == 1 and not popup.is_listening


# ---------------------------------------------------------------- window tracking

class FakeOrch:
    def __init__(self) -> None:
        self.hints: list = []

    def set_window_hint(self, app, title=None) -> None:
        self.hints.append((app, title))


def test_window_hint_follows_switches_and_is_dropped_when_unknown():
    from deskpilot.platform.base import WindowInfo

    popup = FakePopup()
    popup.isActiveWindow = lambda: False
    app = DeskPilotApp.__new__(DeskPilotApp)
    app.popup, app.orch = popup, FakeOrch()
    app._front_window_changed(WindowInfo("ptyxis", "bash"))
    app._front_window_changed(WindowInfo("mutter-x11-frames", ""))  # our own frame
    app._front_window_changed(None)  # a browser: its text is unknown
    assert app.orch.hints == [("ptyxis", "bash"), (None, None)]
    popup.isActiveWindow = lambda: True
    app._front_window_changed(None)  # the popup has focus: keep the user's window
    assert len(app.orch.hints) == 2

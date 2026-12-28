"""Unit tests for the GNOME/Wayland platform layer.

No real D-Bus or portal is touched, and only the kill switch tests start a (harmless) process: the portal session is a fake that
records ``notify`` calls, and external binaries are replaced by monkeypatching.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from dbus_fast import Variant
from PIL import Image

from deskpilot.platform.base import PlatformError, UiElement
from deskpilot.platform.gnome_wayland import capture as capture_module
from deskpilot.platform.gnome_wayland import input as input_module
from deskpilot.platform.gnome_wayland.atspi_tree import AtspiUiTree
from deskpilot.platform.gnome_wayland.capture import FileScreenSource, pipeline_args
from deskpilot.platform.gnome_wayland.input import (
    PortalInputSink,
    can_type_directly,
    char_keysym,
    parse_combo,
    resolve_desktop_id,
)
from deskpilot.platform.gnome_wayland.portal import unpack
from deskpilot.platform.gnome_wayland.portal_session import RemoteDesktopSession, StreamInfo, _parse_stream
from deskpilot.platform.gnome_wayland.shortcuts import to_portal_trigger
from deskpilot.platform.gnome_wayland.windows import AtspiWindowSource

CTRL, SHIFT, ALT = 0xFFE3, 0xFFE1, 0xFFE9
F4 = 0xFFC1
PRESSED, RELEASED = 1, 0
BTN_LEFT, BTN_RIGHT = 0x110, 0x111
NODE_ID = 42


# --------------------------------------------------------------------- helpers

class FakeSession:
    """Stands in for RemoteDesktopSession: records every notify() call."""

    def __init__(self, events: list[tuple[str, tuple[Any, ...]]] | None = None) -> None:
        self.events: list[tuple[str, tuple[Any, ...]]] = events if events is not None else []

    def stream(self, stream_id: int = 0) -> SimpleNamespace:
        return SimpleNamespace(node_id=NODE_ID)

    async def notify(self, member: str, signature: str, *args: Any) -> None:
        self.events.append((member, args))


def _keysyms(events: list[tuple[str, tuple[Any, ...]]]) -> list[tuple[int, int]]:
    return [(args[0], args[1]) for member, args in events if member == "NotifyKeyboardKeysym"]


def _buttons(events: list[tuple[str, tuple[Any, ...]]]) -> list[tuple[int, int]]:
    return [(args[0], args[1]) for member, args in events if member == "NotifyPointerButton"]


def _write_desktop(folder: Path, file_name: str, body: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / file_name).write_text(body, encoding="utf-8")


@pytest.fixture
def desktop_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "apps"
    _write_desktop(folder, "org.mozilla.firefox.desktop",
                   "[Desktop Entry]\nType=Application\nName=Firefox\n")
    _write_desktop(folder, "org.gnome.TextEditor.desktop",
                   "[Desktop Entry]\nType=Application\nName=Text Editor\n"
                   "Name[ar]=محرر النصوص\n")
    _write_desktop(folder, "hidden.desktop",
                   "[Desktop Entry]\nType=Application\nName=Secret Tool\nNoDisplay=true\n")
    return folder


# ------------------------------------------------------- 1. char_keysym

@pytest.mark.parametrize(
    ("char", "expected"),
    [
        ("a", 0x61),
        ("A", 0x41),
        ("é", 0xE9),
        ("ب", 0x01000000 + 0x628),
    ],
)
def test_char_keysym_maps_latin1_directly_and_unicode_via_offset(char: str, expected: int) -> None:
    assert char_keysym(char) == expected


# ------------------------------------------------------- 2. parse_combo

def test_parse_combo_ctrl_l() -> None:
    assert parse_combo("ctrl+l") == [0xFFE3, 0x6C]


@pytest.mark.parametrize("combo", ["Return", "enter"])
def test_parse_combo_return_and_enter_are_the_same_key(combo: str) -> None:
    assert parse_combo(combo) == [0xFF0D]


def test_parse_combo_puts_modifiers_before_lowercased_key() -> None:
    result = parse_combo("shift+ctrl+T")

    assert result[2] == 0x74
    assert len(result) == 3
    assert set(result[:2]) == {CTRL, SHIFT}


def test_parse_combo_alt_f4() -> None:
    assert parse_combo("alt+F4") == [ALT, F4]


def test_parse_combo_single_uppercase_letter_is_not_lowercased() -> None:
    assert parse_combo("A") == [0x41]


@pytest.mark.parametrize("combo", ["", "   ", "+"])
def test_parse_combo_empty_raises(combo: str) -> None:
    with pytest.raises(PlatformError):
        parse_combo(combo)


def test_parse_combo_unknown_key_raises() -> None:
    with pytest.raises(PlatformError):
        parse_combo("ctrl+nonsense")


# ------------------------------------------------------- 3. can_type_directly

def test_can_type_directly_short_ascii() -> None:
    assert can_type_directly("hello world") is True


def test_can_type_directly_rejects_41_chars() -> None:
    assert can_type_directly("a" * 41) is False


def test_can_type_directly_accepts_exactly_40_chars() -> None:
    assert can_type_directly("a" * 40) is True


def test_can_type_directly_rejects_arabic() -> None:
    assert can_type_directly("مرحبا") is False


def test_can_type_directly_rejects_newline() -> None:
    assert can_type_directly("line one\nline two") is False


# ------------------------------------------------------- 4. resolve_desktop_id

def test_resolve_exact_desktop_id(desktop_dir: Path) -> None:
    assert resolve_desktop_id("org.mozilla.firefox", dirs=[desktop_dir]) == "org.mozilla.firefox"


def test_resolve_strips_desktop_suffix(desktop_dir: Path) -> None:
    assert resolve_desktop_id("org.mozilla.firefox.desktop", dirs=[desktop_dir]) == "org.mozilla.firefox"


def test_resolve_name_case_insensitive(desktop_dir: Path) -> None:
    assert resolve_desktop_id("firefox", dirs=[desktop_dir]) == "org.mozilla.firefox"
    assert resolve_desktop_id("FIREFOX", dirs=[desktop_dir]) == "org.mozilla.firefox"


def test_resolve_localized_arabic_name(desktop_dir: Path) -> None:
    assert resolve_desktop_id("محرر النصوص", dirs=[desktop_dir]) == "org.gnome.TextEditor"


def test_resolve_partial_match(desktop_dir: Path) -> None:
    assert resolve_desktop_id("text", dirs=[desktop_dir]) == "org.gnome.TextEditor"


def test_resolve_ignores_no_display_entries(desktop_dir: Path) -> None:
    assert resolve_desktop_id("Secret Tool", dirs=[desktop_dir]) is None


def test_resolve_unknown_returns_none(desktop_dir: Path) -> None:
    assert resolve_desktop_id("spreadsheet-nobody-installed", dirs=[desktop_dir]) is None


@pytest.mark.parametrize("app", ["", "   ", ".desktop"])
def test_resolve_empty_returns_none(desktop_dir: Path, app: str) -> None:
    assert resolve_desktop_id(app, dirs=[desktop_dir]) is None


def test_resolve_hidden_entry_not_found_by_file_id(desktop_dir: Path) -> None:
    assert resolve_desktop_id("hidden", dirs=[desktop_dir]) is None


# ------------------------------------------------------- 5. PortalInputSink

async def test_click_moves_then_presses_and_releases_left_button() -> None:
    session = FakeSession()
    sink = PortalInputSink(session, key_delay_s=0)  # type: ignore[arg-type]

    await sink.click(100.0, 200.0)

    assert session.events[0] == ("NotifyPointerMotionAbsolute", (NODE_ID, 100.0, 200.0))
    assert _buttons(session.events) == [(BTN_LEFT, PRESSED), (BTN_LEFT, RELEASED)]


async def test_right_click_uses_right_button_code() -> None:
    session = FakeSession()
    sink = PortalInputSink(session, key_delay_s=0)  # type: ignore[arg-type]

    await sink.click(1.0, 2.0, button="right")

    assert _buttons(session.events) == [(BTN_RIGHT, PRESSED), (BTN_RIGHT, RELEASED)]


async def test_double_click_sends_two_press_release_pairs() -> None:
    session = FakeSession()
    sink = PortalInputSink(session, key_delay_s=0)  # type: ignore[arg-type]

    await sink.click(5.0, 5.0, count=2)

    assert _buttons(session.events) == [
        (BTN_LEFT, PRESSED), (BTN_LEFT, RELEASED),
        (BTN_LEFT, PRESSED), (BTN_LEFT, RELEASED),
    ]


async def test_key_presses_in_order_and_releases_in_reverse() -> None:
    session = FakeSession()
    sink = PortalInputSink(session, key_delay_s=0)  # type: ignore[arg-type]

    await sink.key("ctrl+l")

    assert _keysyms(session.events) == [
        (CTRL, PRESSED), (0x6C, PRESSED),
        (0x6C, RELEASED), (CTRL, RELEASED),
    ]


async def test_key_releases_held_modifier_when_a_later_press_fails() -> None:
    class FailingSession(FakeSession):
        async def notify(self, member: str, signature: str, *args: Any) -> None:
            if member == "NotifyKeyboardKeysym" and args == (0x6C, PRESSED):
                raise PlatformError("portal went away")
            await super().notify(member, signature, *args)

    session = FailingSession()
    sink = PortalInputSink(session, key_delay_s=0)  # type: ignore[arg-type]

    with pytest.raises(PlatformError):
        await sink.key("ctrl+l")

    # The finally block releases every keysym in reverse, including 'l' which never
    # got pressed. Harmless, but the modifier must be released.
    assert _keysyms(session.events) == [(CTRL, PRESSED), (0x6C, RELEASED), (CTRL, RELEASED)]


async def test_type_text_sends_press_release_per_character() -> None:
    session = FakeSession()
    sink = PortalInputSink(session, key_delay_s=0)  # type: ignore[arg-type]

    await sink.type_text("hi")

    assert _keysyms(session.events) == [
        (0x68, PRESSED), (0x68, RELEASED),
        (0x69, PRESSED), (0x69, RELEASED),
    ]


async def test_type_text_arabic_copies_to_clipboard_then_pastes(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[tuple[str, Any]] = []
    session = FakeSession(events)
    sink = PortalInputSink(session, key_delay_s=0)  # type: ignore[arg-type]

    async def fake_copy(text: str) -> None:
        events.append(("clipboard", text))

    monkeypatch.setattr(input_module, "copy_to_clipboard", fake_copy)

    await sink.type_text("مرحبا")

    assert events[0] == ("clipboard", "مرحبا")
    assert events[1:] == [
        ("NotifyKeyboardKeysym", (CTRL, PRESSED)),
        ("NotifyKeyboardKeysym", (ord("v"), PRESSED)),
        ("NotifyKeyboardKeysym", (ord("v"), RELEASED)),
        ("NotifyKeyboardKeysym", (CTRL, RELEASED)),
    ]


async def test_scroll_down_sends_positive_discrete_steps() -> None:
    session = FakeSession()
    sink = PortalInputSink(session, key_delay_s=0)  # type: ignore[arg-type]

    await sink.scroll("down")

    assert session.events == [("NotifyPointerAxisDiscrete", (0, 3))]


async def test_scroll_up_sends_negative_discrete_steps() -> None:
    session = FakeSession()
    sink = PortalInputSink(session, key_delay_s=0)  # type: ignore[arg-type]

    await sink.scroll("up")

    assert session.events == [("NotifyPointerAxisDiscrete", (0, -3))]


async def test_scroll_with_position_moves_pointer_first() -> None:
    session = FakeSession()
    sink = PortalInputSink(session, key_delay_s=0)  # type: ignore[arg-type]

    await sink.scroll("down", x=10.0, y=20.0)

    assert session.events[0] == ("NotifyPointerMotionAbsolute", (NODE_ID, 10.0, 20.0))
    assert session.events[1] == ("NotifyPointerAxisDiscrete", (0, 3))


# ------------------------------------------------------- 6. to_portal_trigger

@pytest.mark.parametrize(
    ("accel", "expected"),
    [
        ("<Super>space", "LOGO+space"),
        ("<Super>Escape", "LOGO+Escape"),
        ("<Ctrl><Alt>t", "CTRL+ALT+t"),
        ("<Primary>k", "CTRL+k"),
    ],
)
def test_to_portal_trigger_maps_gtk_accelerators(accel: str, expected: str) -> None:
    assert to_portal_trigger(accel) == expected


def test_to_portal_trigger_without_key_raises() -> None:
    with pytest.raises(ValueError):
        to_portal_trigger("<Super>")


# ------------------------------------------------------- 7. capture

def test_pipeline_args_contains_fd_path_and_snapshot_png(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(capture_module, "gst_binary", lambda: "gst-launch-1.0")

    args = pipeline_args(7, 99)

    assert "fd=7" in args
    assert "path=99" in args
    assert "pngenc" in args
    assert "snapshot=true" in args
    assert "fdsink" in args


async def test_file_screen_source_returns_frame_with_image_size(tmp_path: Path) -> None:
    png = tmp_path / "shot.png"
    Image.new("RGB", (640, 480), (10, 20, 30)).save(png)
    source = FileScreenSource(str(png))

    await source.start()
    frame = await source.grab()

    assert frame.logical_size == (640, 480)
    assert frame.image.size == (640, 480)
    assert frame.stream_id == 0


async def test_file_screen_source_start_missing_path_raises(tmp_path: Path) -> None:
    source = FileScreenSource(str(tmp_path / "missing.png"))

    with pytest.raises(PlatformError):
        await source.start()


# ------------------------------------------------------- 8. unpack

def test_unpack_unwraps_nested_variants_in_dicts_and_lists() -> None:
    value = {
        "uris": Variant("as", ["file:///a", "file:///b"]),
        "meta": Variant("a{sv}", {"name": Variant("s", "x"), "rank": Variant("u", 3)}),
        "plain": [Variant("s", "one"), 2],
    }

    assert unpack(value) == {
        "uris": ["file:///a", "file:///b"],
        "meta": {"name": "x", "rank": 3},
        "plain": ["one", 2],
    }


def test_unpack_leaves_plain_values_untouched() -> None:
    assert unpack(5) == 5
    assert unpack("text") == "text"


# ------------------------------------------------------- 9. _parse_stream

def test_parse_stream_reads_size_and_position() -> None:
    info = _parse_stream(5, {"size": (1920, 1080), "position": (0, 0)})

    assert info == StreamInfo(5, (1920, 1080), (0, 0))


def test_parse_stream_missing_size_defaults_to_zero() -> None:
    info = _parse_stream(5, {"position": (1920, 0)})

    assert info == StreamInfo(5, (0, 0), (1920, 0))


def test_parse_stream_missing_everything_defaults_to_zero() -> None:
    assert _parse_stream(3, {}) == StreamInfo(3, (0, 0), (0, 0))


def test_unpack_handles_struct_tuples_inside_variants():
    from dbus_fast import Variant
    from deskpilot.platform.gnome_wayland.portal import unpack
    from deskpilot.platform.gnome_wayland.portal_session import _parse_stream

    streams = unpack([(42, {"size": Variant("(ii)", (1920, 1200)), "position": Variant("(ii)", (0, 0))})])
    node, props = streams[0]
    assert _parse_stream(node, props).logical_size == (1920, 1200)


def test_resolve_prefers_name_over_generic_name(tmp_path):
    from deskpilot.platform.gnome_wayland.input import resolve_desktop_id

    (tmp_path / "a.code.desktop").write_text("[Desktop Entry]\nType=Application\nName=Code\nGenericName=Text Editor\n")
    (tmp_path / "z.TextEditor.desktop").write_text("[Desktop Entry]\nType=Application\nName=Text Editor\n")
    assert resolve_desktop_id("text editor", dirs=[tmp_path]) == "z.TextEditor"


# ----------------------------------------------------------- AT-SPI window source

def test_parse_helper_output() -> None:
    from deskpilot.platform.base import WindowInfo
    from deskpilot.platform.gnome_wayland.windows import parse_helper_output

    assert parse_helper_output(b'{"app": "gnome-calculator", "title": "Calculator"}\n') == WindowInfo(
        "gnome-calculator", "Calculator"
    )
    assert parse_helper_output(b"null\n") is None
    assert parse_helper_output(b"") is None
    assert parse_helper_output(b"Traceback ...") is None
    assert parse_helper_output(b'{"title": "x"}') is None


async def test_window_source_returns_none_when_helper_cannot_run() -> None:
    from deskpilot.platform.gnome_wayland.windows import AtspiWindowSource

    assert await AtspiWindowSource(python="/nonexistent/python3").active_window() is None
    assert await AtspiWindowSource(python="/bin/false").active_window() is None


# ---------------------------------------------------------------- the kill switch

async def test_stopping_during_a_click_releases_the_button() -> None:
    session = FakeSession()
    task = asyncio.create_task(PortalInputSink(session).click(10, 20))
    while not _buttons(session.events):
        await asyncio.sleep(0.001)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert _buttons(session.events) == [(BTN_LEFT, PRESSED), (BTN_LEFT, RELEASED)]


async def test_stopping_ends_the_helper_before_it_acts(tmp_path: Path) -> None:
    helper = tmp_path / "helper"
    helper.write_text(f"#!/bin/sh\ntouch {tmp_path}/started\nsleep 0.4\ntouch {tmp_path}/acted\n")
    helper.chmod(0o755)
    element = UiElement(1, "button", "Delete", "files", 1, (0,))
    for work in (AtspiUiTree(python=str(helper)).press(element), AtspiWindowSource(python=str(helper)).active_window()):
        (tmp_path / "started").unlink(missing_ok=True)
        task = asyncio.create_task(work)
        while not (tmp_path / "started").exists():
            await asyncio.sleep(0.01)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.sleep(0.6)
        assert not (tmp_path / "acted").exists()


async def test_a_session_without_a_stream_is_closed_and_can_be_started_again() -> None:
    class Portal:
        bus = None
        streams: list = []
        closed: list[str] = []

        async def connect(self) -> SimpleNamespace:
            async def call(message: Any) -> None:
                self.closed.append(message.path)

            return SimpleNamespace(call=call)

        def new_token(self, prefix: str) -> str:
            return prefix

        async def request(self, interface: str, member: str, *args: Any) -> dict[str, Any]:
            return {"CreateSession": {"session_handle": "/session"}, "Start": {"streams": self.streams}}.get(member, {})

    portal = Portal()
    session = RemoteDesktopSession(portal)  # type: ignore[arg-type]
    with pytest.raises(PlatformError, match="no screen stream"):
        await session.start()
    assert not session.started and portal.closed == ["/session"]
    portal.streams = [(7, {"size": (100, 50)})]
    await session.start()
    assert session.started and session.stream().node_id == 7

"""Pointer/keyboard injection through the RemoteDesktop portal (HLD §4.9)."""

from __future__ import annotations

import asyncio
import configparser
import logging
import os
import shutil
from pathlib import Path
from typing import Literal

from deskpilot.platform.base import Button, InputSink, PlatformError
from deskpilot.platform.gnome_wayland.portal_session import RemoteDesktopSession

log = logging.getLogger(__name__)

BTN_LEFT, BTN_RIGHT = 0x110, 0x111
PRESSED, RELEASED = 1, 0
AXIS_VERTICAL = 0
SCROLL_STEPS = 3
#: Typing one keysym per character only for short ASCII text; otherwise paste (HLD §4.9).
MAX_KEYSYM_TYPING = 40

KEYSYMS: dict[str, int] = {
    "ctrl": 0xFFE3, "shift": 0xFFE1, "alt": 0xFFE9, "super": 0xFFEB,
    "return": 0xFF0D, "escape": 0xFF1B, "tab": 0xFF09, "backspace": 0xFF08,
    "delete": 0xFFFF, "insert": 0xFF63, "home": 0xFF50, "end": 0xFF57,
    "left": 0xFF51, "up": 0xFF52, "right": 0xFF53, "down": 0xFF54,
    "page_up": 0xFF55, "pageup": 0xFF55, "page_down": 0xFF56, "pagedown": 0xFF56,
    "space": 0x20, "menu": 0xFF67, "print": 0xFF61,
    **{f"f{i}": 0xFFBD + i for i in range(1, 13)},
}
_ALIASES = {"enter": "return", "esc": "escape", "del": "delete", "control": "ctrl",
            "meta": "super", "win": "super", "pgup": "page_up", "pgdn": "page_down"}
MODIFIERS = ("ctrl", "alt", "shift", "super")


def char_keysym(ch: str) -> int:
    """X11 keysym for one character (Latin-1 maps directly, others via the Unicode range)."""
    code = ord(ch)
    if 0x20 <= code <= 0x7E or 0xA0 <= code <= 0xFF:
        return code
    return 0x01000000 + code


def parse_combo(combo: str) -> list[int]:
    """``"ctrl+shift+t"`` → keysyms in press order (modifiers first)."""
    parts = [p.strip() for p in combo.split("+") if p.strip()]
    if not parts:
        raise PlatformError("empty key combo")
    syms: list[int] = []
    for part in parts:
        name = _ALIASES.get(part.lower(), part.lower())
        if name in KEYSYMS:
            syms.append(KEYSYMS[name])
        elif len(part) == 1:
            syms.append(char_keysym(part.lower() if len(parts) > 1 else part))
        else:
            raise PlatformError(f"unknown key {part!r}")
    mods = [s for s in syms if s in {KEYSYMS[m] for m in MODIFIERS}]
    return mods + [s for s in syms if s not in mods]


def can_type_directly(text: str) -> bool:
    return len(text) <= MAX_KEYSYM_TYPING and all(0x20 <= ord(c) <= 0x7E for c in text)


class PortalInputSink(InputSink):
    def __init__(self, session: RemoteDesktopSession, key_delay_s: float = 0.012) -> None:
        self.session = session
        self.key_delay_s = key_delay_s

    async def _move(self, x: float, y: float) -> None:
        node = self.session.stream(0).node_id
        await self.session.notify("NotifyPointerMotionAbsolute", "udd", node, float(x), float(y))

    async def click(self, x: float, y: float, button: Button = "left", count: int = 1) -> None:
        code = BTN_LEFT if button == "left" else BTN_RIGHT
        await self._move(x, y)
        await asyncio.sleep(0.03)
        for _ in range(count):
            try:
                await self.session.notify("NotifyPointerButton", "iu", code, PRESSED)
                await asyncio.sleep(0.02)
            finally:  # the kill switch can stop this at any point; the button must not stay down
                await self.session.notify("NotifyPointerButton", "iu", code, RELEASED)
            await asyncio.sleep(0.06)

    async def scroll(self, direction: Literal["up", "down"], x: float | None = None, y: float | None = None) -> None:
        if x is not None and y is not None:
            await self._move(x, y)
        steps = SCROLL_STEPS if direction == "down" else -SCROLL_STEPS
        await self.session.notify("NotifyPointerAxisDiscrete", "ui", AXIS_VERTICAL, steps)

    async def _keysym(self, sym: int, state: int) -> None:
        await self.session.notify("NotifyKeyboardKeysym", "iu", sym, state)

    async def key(self, combo: str) -> None:
        syms = parse_combo(combo)
        try:
            for sym in syms:
                await self._keysym(sym, PRESSED)
                await asyncio.sleep(self.key_delay_s)
        finally:
            for sym in reversed(syms):
                await self._keysym(sym, RELEASED)

    async def type_text(self, text: str) -> None:
        if can_type_directly(text):
            for ch in text:
                sym = char_keysym(ch)
                try:
                    await self._keysym(sym, PRESSED)
                finally:
                    await self._keysym(sym, RELEASED)
                await asyncio.sleep(self.key_delay_s)
            return
        await copy_to_clipboard(text)
        await asyncio.sleep(0.05)
        await self.key("ctrl+v")

    def app_id(self, app: str) -> str | None:
        return resolve_desktop_id(app)

    async def open_app(self, app: str) -> None:
        desktop_id = resolve_desktop_id(app)
        if desktop_id is None:
            raise PlatformError(f"no installed application matches {app!r}")
        # No pipes: the launched app inherits them and would keep communicate() waiting.
        proc = await asyncio.create_subprocess_exec(
            "gtk-launch", desktop_id,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL, start_new_session=True,
        )
        code = await asyncio.wait_for(proc.wait(), 10)
        if code != 0:
            raise PlatformError(f"gtk-launch {desktop_id} failed (exit {code})")


async def copy_to_clipboard(text: str) -> None:
    if not shutil.which("wl-copy"):
        raise PlatformError("wl-copy not found (install wl-clipboard)")
    # wl-copy forks a child that keeps serving the clipboard; it must not hold our pipes.
    proc = await asyncio.create_subprocess_exec(
        "wl-copy", stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    assert proc.stdin is not None
    proc.stdin.write(text.encode())
    await proc.stdin.drain()
    proc.stdin.close()
    code = await asyncio.wait_for(proc.wait(), 5)
    if code != 0:
        raise PlatformError(f"wl-copy failed (exit {code})")


def application_dirs() -> list[Path]:
    data_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    data_dirs = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    dirs = [data_home, Path(data_home) / "flatpak/exports/share",
            Path("/var/lib/flatpak/exports/share"), *map(Path, data_dirs)]
    return [d / "applications" for d in dirs]


def resolve_desktop_id(app: str, dirs: list[Path] | None = None) -> str | None:
    """Find a .desktop id for ``app`` by file name, then by Name= (case-insensitive)."""
    wanted = app.strip().lower().removesuffix(".desktop")
    if not wanted:
        return None
    by_name: str | None = None
    partial: str | None = None
    for folder in dirs or application_dirs():
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.desktop")):
            desktop_id = path.stem
            names = _desktop_names(path)
            if names is None:  # hidden, broken or not an application
                continue
            if desktop_id.lower() == wanted:
                return desktop_id
            proper, generic = names
            if wanted in proper and by_name is None:
                by_name = desktop_id
            elif partial is None and (
                wanted in generic or any(wanted in n for n in proper) or wanted in desktop_id.lower()
            ):
                partial = desktop_id
    return by_name or partial


def _desktop_names(path: Path) -> tuple[set[str], set[str]] | None:
    """(Name and localized Names, GenericNames) lowercased; None for hidden/non-apps."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read(path, encoding="utf-8")
        entry = parser["Desktop Entry"]
    except (configparser.Error, KeyError, UnicodeDecodeError, OSError):
        return None
    if entry.get("NoDisplay", "false").lower() == "true" or entry.get("Type", "Application") != "Application":
        return None
    proper = {v.lower() for k, v in entry.items() if k == "name" or k.startswith("name[")}
    generic = {v.lower() for k, v in entry.items() if k == "genericname" or k.startswith("genericname[")}
    return proper, generic

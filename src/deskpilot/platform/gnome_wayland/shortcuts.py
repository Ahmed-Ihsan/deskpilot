"""Global shortcuts through the GlobalShortcuts portal (HLD §4.2).

GNOME shows a dialog the first time so the user can confirm or change the keys.
The CLI over the Unix socket (``deskpilot toggle``) remains the fallback.
"""

from __future__ import annotations

import inspect
import logging
import re

from dbus_fast import Message, MessageType, Variant

from deskpilot.platform.base import Callback, HotkeySource
from deskpilot.platform.gnome_wayland.portal import PortalConnection

log = logging.getLogger(__name__)

GS_IFACE = "org.freedesktop.portal.GlobalShortcuts"
TOGGLE_ID, STOP_ID = "toggle", "stop"

_MODIFIER_MAP = {"super": "LOGO", "logo": "LOGO", "ctrl": "CTRL", "control": "CTRL",
                 "primary": "CTRL", "alt": "ALT", "shift": "SHIFT"}


def to_portal_trigger(accel: str) -> str:
    """GTK accelerator (``<Super>space``) → XDG shortcut trigger (``LOGO+space``)."""
    mods = re.findall(r"<([^>]+)>", accel)
    key = re.sub(r"<[^>]+>", "", accel).strip()
    if not key:
        raise ValueError(f"accelerator without a key: {accel!r}")
    parts = [_MODIFIER_MAP.get(m.lower(), m.upper()) for m in mods]
    return "+".join([*parts, key])


class PortalHotkeySource(HotkeySource):
    def __init__(self, conn: PortalConnection, toggle: str = "<Super><Alt>space", stop: str = "<Super><Alt>Escape") -> None:
        self.conn = conn
        self.toggle_accel = toggle
        self.stop_accel = stop
        self.session_handle: str | None = None
        self._handlers: dict[str, Callback] = {}
        self._release_handlers: dict[str, Callback] = {}
        self._rule: str | None = None

    async def start(self, on_toggle: Callback, on_stop: Callback,
                    on_toggle_release: Callback | None = None) -> None:
        bus = await self.conn.connect()
        self._handlers = {TOGGLE_ID: on_toggle, STOP_ID: on_stop}
        self._release_handlers = {TOGGLE_ID: on_toggle_release} if on_toggle_release else {}
        created = await self.conn.request(
            GS_IFACE, "CreateSession", "a{sv}", [],
            {"session_handle_token": Variant("s", self.conn.new_token("gs"))},
        )
        self.session_handle = created["session_handle"]

        self._rule = f"type='signal',interface='{GS_IFACE}'"  # Activated and Deactivated
        await self.conn._add_match(self._rule)  # noqa: SLF001 - same package
        bus.add_message_handler(self._on_message)

        shortcuts = [
            (TOGGLE_ID, {"description": Variant("s", "Show/hide DeskPilot"),
                         "preferred_trigger": Variant("s", to_portal_trigger(self.toggle_accel))}),
            (STOP_ID, {"description": Variant("s", "Stop DeskPilot (kill switch)"),
                       "preferred_trigger": Variant("s", to_portal_trigger(self.stop_accel))}),
        ]
        result = await self.conn.request(
            GS_IFACE, "BindShortcuts", "oa(sa{sv})sa{sv}", [self.session_handle, shortcuts, ""], {}
        )
        bound = {sid: props.get("trigger_description", "") for sid, props in result.get("shortcuts", [])}
        log.info("global shortcuts bound: %s", bound)

    def _on_message(self, msg: Message) -> bool:
        if (msg.message_type == MessageType.SIGNAL and msg.interface == GS_IFACE
                and msg.member in ("Activated", "Deactivated") and msg.body
                and msg.body[0] == self.session_handle):
            table = self._handlers if msg.member == "Activated" else self._release_handlers
            handler = table.get(msg.body[1])
            if handler is not None:
                result = handler()
                if inspect.isawaitable(result):
                    import asyncio

                    asyncio.ensure_future(result)
        return False

    async def close(self) -> None:
        if self.conn.bus is not None:
            self.conn.bus.remove_message_handler(self._on_message)
            if self.session_handle:
                try:
                    await self.conn.bus.call(Message(
                        destination="org.freedesktop.portal.Desktop", path=self.session_handle,
                        interface="org.freedesktop.portal.Session", member="Close"))
                except Exception:  # noqa: BLE001
                    log.debug("shortcut session close failed", exc_info=True)
        self.session_handle = None

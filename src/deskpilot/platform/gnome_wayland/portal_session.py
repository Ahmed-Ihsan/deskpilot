"""Combined RemoteDesktop + ScreenCast portal session (HLD §4.5).

One GNOME permission dialog grants both screen capture and input injection. The
restore token (persist_mode=2) is saved so later runs don't ask again.
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass

from dbus_fast import Variant

from deskpilot.platform.base import PlatformError
from deskpilot.platform.gnome_wayland.portal import PortalConnection

log = logging.getLogger(__name__)

RD_IFACE = "org.freedesktop.portal.RemoteDesktop"
SC_IFACE = "org.freedesktop.portal.ScreenCast"

DEVICE_KEYBOARD, DEVICE_POINTER = 1, 2
SOURCE_MONITOR = 1
CURSOR_EMBEDDED = 2
PERSIST_UNTIL_REVOKED = 2


@dataclass(frozen=True)
class StreamInfo:
    node_id: int
    logical_size: tuple[int, int]
    position: tuple[int, int]


class TokenStore:
    """Minimal protocol satisfied by ``deskpilot.config.RestoreTokenStore``."""

    def load(self) -> str | None: ...
    def save(self, token: str) -> None: ...
    def clear(self) -> None: ...


class RemoteDesktopSession:
    def __init__(self, conn: PortalConnection, tokens: TokenStore | None = None) -> None:
        self.conn = conn
        self.tokens = tokens
        self.session_handle: str | None = None
        self.streams: list[StreamInfo] = []
        self._pw_fd: int | None = None

    @property
    def started(self) -> bool:
        return self.session_handle is not None

    async def start(self) -> None:
        """Create the session and show (or restore) the permission dialog.

        Raises PermissionDenied if the user refuses.
        """
        if self.started:
            return
        await self.conn.connect()
        if await screen_locked(self.conn):
            # Mutter refuses remote-desktop sessions while locked ("Session creation inhibited").
            raise PlatformError("the screen is locked; unlock it and try again")
        created = await self.conn.request(
            RD_IFACE, "CreateSession", "a{sv}", [],
            {"session_handle_token": Variant("s", self.conn.new_token("session"))},
        )
        handle = created["session_handle"]

        try:
            streams = await self._ask_for_screen(handle)
        except asyncio.CancelledError:
            # Nobody waits for the answer any more; without this, a late yes would share the screen.
            await self._close_handle(handle)
            raise
        # Only now: a session that counts as started is never opened again.
        self.session_handle, self.streams = handle, streams
        log.info("portal session started: %s", self.streams)

    async def _ask_for_screen(self, handle: str) -> list[StreamInfo]:
        """Choose what the session may do and wait for the user's answer."""
        restore = self.tokens.load() if self.tokens else None
        device_opts = {
            "types": Variant("u", DEVICE_KEYBOARD | DEVICE_POINTER),
            "persist_mode": Variant("u", PERSIST_UNTIL_REVOKED),
        }
        if restore:
            device_opts["restore_token"] = Variant("s", restore)
        await self.conn.request(RD_IFACE, "SelectDevices", "oa{sv}", [handle], device_opts)

        await self.conn.request(
            SC_IFACE, "SelectSources", "oa{sv}", [handle],
            {
                "types": Variant("u", SOURCE_MONITOR),
                "multiple": Variant("b", False),
                "cursor_mode": Variant("u", CURSOR_EMBEDDED),
            },
        )
        try:
            started = await self.conn.request(RD_IFACE, "Start", "osa{sv}", [handle, ""], {})
        except Exception:
            if restore and self.tokens:
                self.tokens.clear()  # token may be stale; next start asks again
            raise

        new_token = started.get("restore_token")
        if new_token and self.tokens:
            self.tokens.save(new_token)  # first, so a later failure doesn't cost the approval
        streams = [_parse_stream(node, props) for node, props in started.get("streams", [])]
        if not streams:
            await self._close_handle(handle)
            raise PlatformError("the portal session has no screen stream")
        return streams

    def stream(self, stream_id: int = 0) -> StreamInfo:
        if not self.streams:
            raise PlatformError("portal session not started")
        return self.streams[stream_id]

    async def pipewire_fd(self) -> int:
        """File descriptor for the PipeWire remote that carries the screen stream."""
        if self._pw_fd is None:
            reply = await self.conn.call(
                SC_IFACE, "OpenPipeWireRemote", "oa{sv}", [self.session_handle, {}]
            )
            index = reply.body[0]
            if not reply.unix_fds or index >= len(reply.unix_fds):
                raise PlatformError("OpenPipeWireRemote returned no file descriptor")
            self._pw_fd = reply.unix_fds[index]
        return self._pw_fd

    async def notify(self, member: str, signature: str, *args) -> None:
        """Send one RemoteDesktop Notify* input event."""
        if not self.started:
            raise PlatformError("portal session not started")
        await self.conn.call(RD_IFACE, member, "oa{sv}" + signature, [self.session_handle, {}, *args])

    async def close(self) -> None:
        if self.session_handle:
            await self._close_handle(self.session_handle)
            self.session_handle = None
        self.streams = []
        if self._pw_fd is not None:
            try:
                os.close(self._pw_fd)
            except OSError:
                pass
            self._pw_fd = None

    async def _close_handle(self, handle: str) -> None:
        try:
            bus = await self.conn.connect()
            from dbus_fast import Message

            await bus.call(Message(
                destination="org.freedesktop.portal.Desktop", path=handle,
                interface="org.freedesktop.portal.Session", member="Close",
            ))
        except Exception:  # noqa: BLE001
            log.debug("session close failed", exc_info=True)


async def screen_locked(conn: PortalConnection) -> bool:
    """True if the GNOME screen shield is active. Unknown → False."""
    from dbus_fast import Message, MessageType

    try:
        reply = await conn.bus.call(Message(
            destination="org.gnome.ScreenSaver", path="/org/gnome/ScreenSaver",
            interface="org.gnome.ScreenSaver", member="GetActive"))
    except Exception:  # noqa: BLE001
        return False
    return bool(reply and reply.message_type == MessageType.METHOD_RETURN and reply.body and reply.body[0])


def _parse_stream(node_id: int, props: dict) -> StreamInfo:
    size = props.get("size") or (0, 0)
    pos = props.get("position") or (0, 0)
    return StreamInfo(node_id=int(node_id), logical_size=(int(size[0]), int(size[1])),
                      position=(int(pos[0]), int(pos[1])))

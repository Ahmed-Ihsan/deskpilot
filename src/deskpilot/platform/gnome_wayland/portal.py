"""Shared xdg-desktop-portal connection and the Request/Response call pattern.

Portal methods that need user interaction return a Request object path and later
emit ``org.freedesktop.portal.Request.Response`` on it. We subscribe to that signal
*before* making the call (using our own ``handle_token``), so the reply can never
be missed.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
from typing import Any

from dbus_fast import BusType, Message, MessageType, Variant
from dbus_fast.aio import MessageBus

from deskpilot.platform.base import PermissionDenied, PlatformError

log = logging.getLogger(__name__)

PORTAL_BUS = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
REQUEST_IFACE = "org.freedesktop.portal.Request"
APP_ID = "io.github.deskpilot"

#: Response codes from org.freedesktop.portal.Request::Response
_RESPONSE_OK, _RESPONSE_CANCELLED = 0, 1


class PortalConnection:
    """One session-bus connection used by every portal service of the app.

    For unsandboxed apps the portal derives the app id from a host registry call,
    which must happen before any other portal call on the connection.
    """

    def __init__(self, app_id: str = APP_ID) -> None:
        self.app_id = app_id
        self.bus: MessageBus | None = None
        self._tokens = itertools.count(1)
        self._lock = asyncio.Lock()

    async def connect(self) -> MessageBus:
        async with self._lock:
            if self.bus is None:
                try:
                    bus = await MessageBus(bus_type=BusType.SESSION, negotiate_unix_fd=True).connect()
                except Exception as exc:  # noqa: BLE001
                    raise PlatformError(f"cannot connect to the session bus: {exc}") from exc
                self.bus = bus
                await self._register_app_id()
        return self.bus

    async def _register_app_id(self) -> None:
        try:
            await self.call(
                "org.freedesktop.host.portal.Registry", "Register", "sa{sv}", [self.app_id, {}]
            )
        except PlatformError as exc:  # older portal: no registry, app id comes from the .desktop/cgroup
            log.info("host portal registry unavailable (%s); continuing", exc)

    @property
    def sender_token(self) -> str:
        assert self.bus is not None and self.bus.unique_name
        return self.bus.unique_name.lstrip(":").replace(".", "_")

    def new_token(self, prefix: str = "deskpilot") -> str:
        return f"{prefix}_{next(self._tokens)}"

    async def call(self, interface: str, member: str, signature: str = "", body: list | None = None) -> Message:
        """Plain method call on the portal object. Raises PlatformError on D-Bus errors."""
        bus = self.bus or await self.connect()
        reply = await bus.call(
            Message(
                destination=PORTAL_BUS,
                path=PORTAL_PATH,
                interface=interface,
                member=member,
                signature=signature,
                body=body or [],
            )
        )
        if reply is None or reply.message_type == MessageType.ERROR:
            detail = reply.body[0] if reply and reply.body else "no reply"
            raise PlatformError(f"{interface}.{member} failed: {reply.error_name if reply else ''} {detail}")
        return reply

    async def request(
        self,
        interface: str,
        member: str,
        signature: str,
        body: list,
        options: dict[str, Variant],
        timeout: float = 120.0,
    ) -> dict[str, Any]:
        """Call a Request-returning method and wait for its Response.

        ``options`` is the trailing a{sv}; ``handle_token`` is added here.
        Returns the results dict with variants unpacked. Raises PermissionDenied
        if the user cancels the dialog.
        """
        bus = await self.connect()
        token = self.new_token()
        request_path = f"/org/freedesktop/portal/desktop/request/{self.sender_token}/{token}"
        future: asyncio.Future[tuple[int, dict]] = asyncio.get_running_loop().create_future()

        def on_message(msg: Message) -> bool:
            if (
                msg.message_type == MessageType.SIGNAL
                and msg.path == request_path
                and msg.interface == REQUEST_IFACE
                and msg.member == "Response"
                and not future.done()
            ):
                future.set_result((msg.body[0], msg.body[1]))
            return False

        rule = f"type='signal',interface='{REQUEST_IFACE}',member='Response',path='{request_path}'"
        await self._add_match(rule)
        bus.add_message_handler(on_message)
        try:
            options = {**options, "handle_token": Variant("s", token)}
            await self.call(interface, member, signature, [*body, options])
            code, results = await asyncio.wait_for(future, timeout)
        except TimeoutError as exc:
            raise PlatformError(f"{interface}.{member}: no response from the portal") from exc
        finally:
            bus.remove_message_handler(on_message)
            await self._remove_match(rule)

        if code == _RESPONSE_CANCELLED:
            raise PermissionDenied(f"{member}: the user cancelled the permission dialog")
        if code != _RESPONSE_OK:
            raise PlatformError(f"{member}: portal returned response code {code}")
        return {key: unpack(value) for key, value in results.items()}

    async def _add_match(self, rule: str) -> None:
        await self._dbus("AddMatch", rule)

    async def _remove_match(self, rule: str) -> None:
        try:
            await self._dbus("RemoveMatch", rule)
        except Exception:  # noqa: BLE001 - best effort
            pass

    async def _dbus(self, member: str, rule: str) -> None:
        assert self.bus is not None
        await self.bus.call(
            Message(
                destination="org.freedesktop.DBus",
                path="/org/freedesktop/DBus",
                interface="org.freedesktop.DBus",
                member=member,
                signature="s",
                body=[rule],
            )
        )

    async def close(self) -> None:
        if self.bus is not None:
            self.bus.disconnect()
            self.bus = None


def unpack(value: Any) -> Any:
    """Recursively unwrap dbus-fast Variants."""
    if isinstance(value, Variant):
        return unpack(value.value)
    if isinstance(value, dict):
        return {k: unpack(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):  # dbus-fast gives structs as tuples or lists
        return [unpack(v) for v in value]
    return value

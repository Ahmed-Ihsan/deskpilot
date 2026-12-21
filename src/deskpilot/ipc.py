"""Unix-socket control channel between the running app and the ``deskpilot`` CLI.

The CLI (``deskpilot toggle`` / ``deskpilot stop``) sends one ASCII line such as
``toggle\\n`` to the socket; the running app dispatches it to a registered
handler and replies with ``ok\\n`` or ``error <reason>\\n``. This lets a custom
GNOME shortcut drive the app without a global hotkey daemon.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import os
import socket
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from pathlib import Path
from types import TracebackType
from typing import Self

log = logging.getLogger(__name__)

MAX_COMMAND_BYTES = 64
MAX_REPLY_BYTES = 512
DEFAULT_TIMEOUT = 2.0
_SOCKET_NAME = "deskpilot.sock"

Handler = Callable[[], Awaitable[None] | None]


class IPCError(RuntimeError):
    """Base class for control-channel failures."""


class AlreadyRunning(IPCError):
    """Another instance is already serving the control socket."""


class NotRunning(IPCError):
    """No app is listening on the control socket."""


def socket_path() -> Path:
    """Return the control socket path, preferring ``$XDG_RUNTIME_DIR``."""
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
    if runtime_dir:
        return Path(runtime_dir) / _SOCKET_NAME
    return Path(f"/tmp/deskpilot-{os.getuid()}.sock")


def _encode_command(cmd: str) -> bytes:
    if not cmd or "\n" in cmd or not cmd.isascii():
        raise ValueError(f"invalid control command: {cmd!r}")
    payload = cmd.encode("ascii") + b"\n"
    if len(payload) > MAX_COMMAND_BYTES:
        raise ValueError("control command too long")
    return payload


class ControlServer:
    """Serves one-line commands on a Unix socket and dispatches them to handlers."""

    def __init__(self, handlers: Mapping[str, Handler], path: Path | None = None) -> None:
        self._handlers: dict[str, Handler] = dict(handlers)
        self._path = path if path is not None else socket_path()
        self._server: asyncio.AbstractServer | None = None

    async def start(self) -> None:
        if self._path.exists():
            await self._clear_stale_socket()
        # Bind with a 077 umask so the socket is never world-accessible, even briefly.
        old_umask = os.umask(0o077)
        try:
            self._server = await asyncio.start_unix_server(
                self._handle, path=str(self._path), limit=MAX_COMMAND_BYTES
            )
        finally:
            os.umask(old_umask)
        os.chmod(self._path, 0o600)
        log.info("control socket listening at %s", self._path)

    async def _clear_stale_socket(self) -> None:
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_unix_connection(str(self._path)), DEFAULT_TIMEOUT
            )
        except (ConnectionRefusedError, FileNotFoundError):
            with suppress(FileNotFoundError):
                self._path.unlink()
            log.info("removed stale control socket %s", self._path)
            return
        writer.close()
        with suppress(Exception):
            await writer.wait_closed()
        raise AlreadyRunning(f"deskpilot is already running ({self._path})")

    async def close(self) -> None:
        if self._server is None:
            return
        self._server.close()
        await self._server.wait_closed()
        self._server = None
        with suppress(FileNotFoundError):
            self._path.unlink()

    async def __aenter__(self) -> Self:
        await self.start()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            reply = await self._serve_one(reader)
            if reply is not None:
                writer.write(f"{reply}\n".encode("ascii", errors="replace"))
                await writer.drain()
        except (ConnectionError, asyncio.TimeoutError):
            log.debug("control client disconnected before completing a command")
        finally:
            writer.close()
            with suppress(Exception):
                await writer.wait_closed()

    async def _serve_one(self, reader: asyncio.StreamReader) -> str | None:
        try:
            raw = await asyncio.wait_for(reader.readuntil(b"\n"), DEFAULT_TIMEOUT)
        except asyncio.IncompleteReadError:
            return None  # client closed without sending a command (e.g. a probe)
        except asyncio.LimitOverrunError:
            return "error command too long"
        try:
            cmd = raw.decode("ascii").strip()
        except UnicodeDecodeError:
            return "error invalid command"
        return await self._dispatch(cmd)

    async def _dispatch(self, cmd: str) -> str:
        if cmd == "ping":
            return "ok"
        handler = self._handlers.get(cmd)
        if handler is None:
            return "error unknown command"
        try:
            result = handler()
            if inspect.isawaitable(result):
                await result
        except Exception as exc:
            log.exception("control command %r failed", cmd)
            return f"error {type(exc).__name__}"
        return "ok"


async def send_command(
    cmd: str, path: Path | None = None, timeout: float = DEFAULT_TIMEOUT
) -> str:
    """Send ``cmd`` to the running app and return its reply line."""
    payload = _encode_command(cmd)
    target = path if path is not None else socket_path()
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_unix_connection(str(target)), timeout
        )
    except (FileNotFoundError, ConnectionRefusedError) as exc:
        raise NotRunning(f"deskpilot is not running ({target})") from exc
    except TimeoutError as exc:
        raise IPCError(f"timed out connecting to {target}") from exc
    try:
        writer.write(payload)
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), timeout)
    except TimeoutError as exc:
        raise IPCError(f"timed out waiting for reply to {cmd!r}") from exc
    finally:
        writer.close()
        with suppress(Exception):
            await writer.wait_closed()
    return _decode_reply(line)


def send_command_sync(
    cmd: str, path: Path | None = None, timeout: float = DEFAULT_TIMEOUT
) -> str:
    """Blocking variant of :func:`send_command` for use before any event loop exists."""
    payload = _encode_command(cmd)
    target = path if path is not None else socket_path()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(str(target))
            sock.sendall(payload)
            line = _recv_reply(sock)
    except (FileNotFoundError, ConnectionRefusedError) as exc:
        raise NotRunning(f"deskpilot is not running ({target})") from exc
    except TimeoutError as exc:
        raise IPCError(f"timed out talking to {target}") from exc
    return _decode_reply(line)


def _recv_reply(sock: socket.socket) -> bytes:
    buf = bytearray()
    while b"\n" not in buf and len(buf) < MAX_REPLY_BYTES:
        chunk = sock.recv(MAX_REPLY_BYTES - len(buf))
        if not chunk:
            break
        buf.extend(chunk)
    return bytes(buf)


def _decode_reply(line: bytes) -> str:
    reply = line.decode("ascii", errors="replace").strip()
    if not reply:
        raise IPCError("deskpilot closed the connection without replying")
    return reply

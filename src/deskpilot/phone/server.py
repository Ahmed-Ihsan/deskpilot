"""Answers linked phones over HTTPS on the local network. The protocol is in the design of the phone app."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import ssl
from collections import defaultdict
from collections.abc import Callable
from typing import Any, Protocol

import h11

from deskpilot.core.phone import PhoneEvent, PhoneProblem, PhoneQuestion
from deskpilot.phone.address import is_local
from deskpilot.phone.connection import Connection, Gone, TooLarge
from deskpilot.phone.identity import Identity
from deskpilot.phone.registry import Phone, Registry
from deskpilot.phone.request import BadRequest, read_json, read_question, text_of

log = logging.getLogger(__name__)

API = 1
MAX_CONNECTIONS = 8
MAX_BODY = 16 * 1024 * 1024
MAX_PAIR_BODY = 4096
HEADER_SECONDS = 10.0
BODY_SECONDS = 60.0
#: A phone that confirms nothing for this long has left the network. The "wait" lines give it something to confirm.
LOST_SECONDS = 12
#: A phone hears at least this often that the computer is still there.
WAIT_SECONDS = 5.0


class Desk(Protocol):
    """Where questions are answered: the orchestrator."""

    def document_names(self) -> tuple[str, ...]: ...

    async def ask_from_phone(self, question: PhoneQuestion, tell: Callable[[PhoneEvent], None]) -> None:
        """Cancelling it stops the question."""


class PhoneServer:
    def __init__(self, desk: Desk, registry: Registry, identity: Identity, port: int, *, computer: str,
                 hears: Callable[[], bool], version: str, on_paired: Callable[[Phone], None] = lambda phone: None,
                 host: str = "0.0.0.0") -> None:
        self._desk, self._registry, self._identity = desk, registry, identity
        self.port = port
        self._computer, self._hears, self._version = computer, hears, version
        self._on_paired, self._host = on_paired, host
        self._server: asyncio.Server | None = None
        self._open: dict[asyncio.Task[Any], Connection] = {}
        #: Those of them that have not shown the token of a linked phone, oldest first.
        self._strangers: dict[asyncio.Task[Any], None] = {}
        self._of_phone: defaultdict[str, set[asyncio.Task[Any]]] = defaultdict(set)
        self._answers: defaultdict[str, set[asyncio.Task[None]]] = defaultdict(set)

    @property
    def connections(self) -> int:
        return len(self._open)

    async def start(self) -> None:
        """Raises OSError if the port is taken."""
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(self._identity.cert, self._identity.key)
        self._server = await asyncio.start_server(
            self._serve, self._host, self.port, ssl=context, ssl_handshake_timeout=HEADER_SECONDS)
        self.port = self._server.sockets[0].getsockname()[1]
        log.info("linked phones are served on port %d", self.port)

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        await self._cut(set(self._open))

    async def drop(self, phone_id: str) -> None:
        """End everything a phone is doing here, after it was removed."""
        await self._cut(set(self._of_phone.get(phone_id, ())))

    async def _cut(self, handlers: set[asyncio.Task[Any]]) -> None:
        for handler in handlers:
            handler.cancel()
        await asyncio.gather(*handlers, return_exceptions=True)

    # ------------------------------------------------------------ one connection

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        connection = Connection(reader, writer)
        peer = writer.get_extra_info("peername")
        if peer is None or not is_local(peer[0]) or not self._make_room():
            connection.abort()
            return
        _notice_loss(writer)
        handler = asyncio.current_task()
        assert handler is not None
        self._open[handler] = connection
        self._strangers[handler] = None
        try:
            await self._handle(connection)
            await connection.close()
        except asyncio.CancelledError:  # dropped or closing; nobody waits for more
            connection.abort()
        except (Gone, TimeoutError, OSError, h11.LocalProtocolError) as exc:
            log.debug("a connection ended early: %s", type(exc).__name__)
            connection.abort()
        except Exception:  # noqa: BLE001 - one request must not end the server
            log.exception("a request of a phone failed")
            connection.abort()
        finally:
            self._open.pop(handler, None)
            self._strangers.pop(handler, None)

    def _make_room(self) -> bool:
        """Anybody on the network can hold connections open, so the oldest stranger makes way for a newcomer."""
        if len(self._open) < MAX_CONNECTIONS:
            return True
        oldest = next(iter(self._strangers), None)
        if oldest is None:
            return False
        oldest.cancel()
        del self._open[oldest], self._strangers[oldest]
        return True

    async def _handle(self, connection: Connection) -> None:
        async with asyncio.timeout(HEADER_SECONDS):
            request = await connection.request()
        route = (request.method, request.target)
        try:
            if route == (b"POST", b"/v1/pair"):
                await self._pair(connection)
                return
            phone = self._registry.find(_token(request))
            if phone is None:
                await connection.reply(401, {"error": "unknown_phone"})
                return
            handler = asyncio.current_task()
            assert handler is not None
            self._strangers.pop(handler, None)
            self._of_phone[phone.id].add(handler)
            try:
                if route == (b"GET", b"/v1/hello"):
                    await self._hello(connection)
                elif route == (b"POST", b"/v1/ask"):
                    await self._ask(connection, phone)
                elif route == (b"POST", b"/v1/stop"):
                    await connection.reply(200, {"stopped": self._stop(phone)})
                else:
                    await connection.reply(404, {"error": "not_found"})
            finally:
                self._of_phone[phone.id].discard(handler)
        except BadRequest:
            await connection.reply(400, {"error": "bad_request"})
        except TooLarge:
            await connection.reply(413, {"error": "too_large"})

    async def _body(self, connection: Connection, limit: int, seconds: float) -> bytes:
        async with asyncio.timeout(seconds):
            return await connection.body(limit)

    # ------------------------------------------------------------ requests

    async def _pair(self, connection: Connection) -> None:
        data = read_json(await self._body(connection, MAX_PAIR_BODY, HEADER_SECONDS))
        paired = self._registry.pair(text_of(data, "code"), text_of(data, "name"))
        if paired is None:
            await connection.reply(403, {"error": "bad_code"})
            return
        phone, token = paired
        self._on_paired(phone)
        await connection.reply(200, {"id": phone.id, "token": token, "computer": self._computer})

    async def _hello(self, connection: Connection) -> None:
        await connection.reply(200, {
            "api": API, "version": self._version, "computer": self._computer, "hears": self._hears(),
            "documents": list(self._desk.document_names())})

    def _stop(self, phone: Phone) -> bool:
        answers = self._answers.get(phone.id, set())
        for answer in answers:
            answer.cancel()
        return bool(answers)

    async def _ask(self, connection: Connection, phone: Phone) -> None:
        body = await self._body(connection, MAX_BODY, BODY_SECONDS)
        try:
            question = await asyncio.to_thread(read_question, body)
        except PhoneProblem as exc:
            await connection.begin_lines()
            await connection.line(_line(PhoneEvent("error", str(exc), kind=exc.kind)))
            await connection.end_lines()
            return
        del body
        told: asyncio.Queue[PhoneEvent | None] = asyncio.Queue()
        await connection.begin_lines()
        answer = asyncio.create_task(self._desk.ask_from_phone(question, told.put_nowait))
        self._answers[phone.id].add(answer)
        answer.add_done_callback(lambda _: told.put_nowait(None))
        gone = asyncio.create_task(connection.closed_by_peer())
        gone.add_done_callback(lambda _: answer.cancel())
        try:
            ended = await self._tell(connection, told)
            if not ended and not gone.done():
                await connection.line(_line(_end_of(answer)))
            await connection.end_lines()
        finally:
            self._answers[phone.id].discard(answer)
            gone.cancel()
            answer.cancel()
            await asyncio.gather(gone, answer, return_exceptions=True)

    async def _tell(self, connection: Connection, told: asyncio.Queue[PhoneEvent | None]) -> bool:
        """Pass everything on until the answer is over. Whether its end was told."""
        ended = False
        while True:
            try:
                async with asyncio.timeout(WAIT_SECONDS):
                    event = await told.get()
            except TimeoutError:
                await connection.line({"type": "wait"})
                continue
            if event is None:
                return ended
            ended = event.type in ("done", "error")
            await connection.line(_line(event))


def _notice_loss(writer: asyncio.StreamWriter) -> None:
    """End the connection of a phone that is out of range. Elsewhere than on Linux the system decides when."""
    if hasattr(socket, "TCP_USER_TIMEOUT"):
        with contextlib.suppress(OSError):
            writer.get_extra_info("socket").setsockopt(
                socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT, LOST_SECONDS * 1000)


def _token(request: h11.Request) -> str:
    value = next((value for name, value in request.headers if name == b"authorization"), b"")
    return value.removeprefix(b"Bearer ").decode("latin-1") if value.startswith(b"Bearer ") else ""


def _end_of(answer: asyncio.Task[None]) -> PhoneEvent:
    """The last word on an answer that ended without one."""
    if answer.cancelled():
        return PhoneEvent("error", "Stopped", kind="stopped")
    if (exc := answer.exception()) is not None:
        log.error("answering a phone failed", exc_info=exc)
    return PhoneEvent("error", "Something went wrong / حدث خطأ", kind="other")


def _line(event: PhoneEvent) -> dict[str, Any]:
    if event.type == "sources":
        return {"type": "sources", "items": [
            {"label": label, "document": document, "page": page} for label, document, page in event.sources]}
    if event.type == "error":
        return {"type": "error", "kind": event.kind or "other", "message": event.text}
    return {"type": event.type} if event.type == "thinking" else {"type": event.type, "text": event.text}

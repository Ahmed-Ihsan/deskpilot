"""One HTTP request on one connection. ``h11`` does the reading of HTTP itself."""

from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any

import h11

_PIECE = 65536
#: How long an answer waits for the rest of a request nobody wants. Closing earlier can lose the answer.
_DRAIN_SECONDS = 5.0


class TooLarge(Exception):
    pass


class Gone(Exception):
    """The other side closed the connection or does not speak HTTP."""


class Connection:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._reader, self._writer = reader, writer
        self._http = h11.Connection(h11.SERVER, max_incomplete_event_size=16384)

    async def _next_event(self) -> Any:
        while True:
            try:
                event = self._http.next_event()
            except h11.RemoteProtocolError as exc:
                raise Gone from exc
            if event is not h11.NEED_DATA:
                return event
            self._http.receive_data(await self._reader.read(_PIECE))

    async def request(self) -> h11.Request:
        event = await self._next_event()
        if not isinstance(event, h11.Request):
            raise Gone
        return event

    async def body(self, limit: int) -> bytes:
        parts, size = [], 0
        while isinstance(event := await self._next_event(), h11.Data):
            size += len(event.data)
            if size > limit:
                raise TooLarge
            parts.append(bytes(event.data))
        if not isinstance(event, h11.EndOfMessage):
            raise Gone
        return b"".join(parts)

    async def reply(self, status: int, data: dict[str, Any]) -> None:
        content = json.dumps(data, ensure_ascii=False).encode()
        await self._send(
            h11.Response(status_code=status, headers=[
                ("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(content))),
                ("Connection", "close")]),
            h11.Data(data=content), h11.EndOfMessage())
        await self._drop_the_rest()

    async def begin_lines(self) -> None:
        await self._send(h11.Response(status_code=200, headers=[
            ("Content-Type", "application/x-ndjson; charset=utf-8"), ("Connection", "close")]))

    async def line(self, data: dict[str, Any]) -> None:
        await self._send(h11.Data(data=json.dumps(data, ensure_ascii=False).encode() + b"\n"))

    async def end_lines(self) -> None:
        await self._send(h11.EndOfMessage())

    async def closed_by_peer(self) -> None:
        """Returns when the other side is gone. Only after the request was read."""
        with contextlib.suppress(ConnectionError, OSError):
            while await self._reader.read(_PIECE):
                pass

    async def close(self) -> None:
        self._writer.close()
        try:
            async with asyncio.timeout(1):
                await self._writer.wait_closed()
        except (TimeoutError, OSError):
            self._writer.transport.abort()

    def abort(self) -> None:
        self._writer.transport.abort()

    async def _send(self, *events: Any) -> None:
        for event in events:
            self._writer.write(self._http.send(event) or b"")
        await self._writer.drain()

    async def _drop_the_rest(self) -> None:
        with contextlib.suppress(TimeoutError, Gone, OSError):
            async with asyncio.timeout(_DRAIN_SECONDS):
                while isinstance(await self._next_event(), h11.Data):
                    pass

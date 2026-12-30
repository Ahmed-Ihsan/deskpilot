"""The switch for phones: brings identity, list, server and beacon together for the app."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path

from deskpilot.phone.address import own_addresses, pair_link
from deskpilot.phone.discovery import Beacon
from deskpilot.phone.identity import load_or_create
from deskpilot.phone.registry import Phone, Registry
from deskpilot.phone.server import Desk, PhoneServer

log = logging.getLogger(__name__)


class PhoneAccess:
    def __init__(self, folder: Path, desk: Desk, port: int, *, computer: str, hears: Callable[[], bool],
                 version: str, changed: Callable[[], None]) -> None:
        """``changed`` is called when a phone was linked."""
        self._folder, self._desk, self._port = folder, desk, port
        self._computer, self._hears, self._version, self._changed = computer, hears, version, changed
        self._registry = Registry(folder)
        self._server: PhoneServer | None = None
        self._beacon: Beacon | None = None
        self._fingerprint = ""
        self._lock = asyncio.Lock()
        #: why it could not be switched on: "port", or ""
        self.problem = ""

    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def phones(self) -> tuple[Phone, ...]:
        return self._registry.phones

    async def resume(self) -> None:
        """At the start of the app: as it was left."""
        if self._registry.enabled:
            async with self._lock:
                await self._start()

    async def switch(self, on: bool) -> None:
        async with self._lock:
            await (self._start() if on else self._stop())
            self._registry.enabled = self.running

    async def remove(self, phone_id: str) -> None:
        self._registry.remove(phone_id)
        if self._server is not None:
            await self._server.drop(phone_id)

    async def close(self) -> None:
        async with self._lock:
            await self._stop()

    def new_link(self) -> str:
        """What the QR code says now; "" while nothing can be linked. The link before it no longer counts."""
        addresses = own_addresses() if self.running else []
        return pair_link(addresses, self._port, self._fingerprint, self._registry.new_code()) if addresses else ""

    def end_link(self) -> None:
        self._registry.end_code()

    async def _start(self) -> None:
        self.problem = ""
        if self.running:
            return
        try:
            identity = await asyncio.to_thread(load_or_create, self._folder)
            server = PhoneServer(self._desk, self._registry, identity, self._port, computer=self._computer,
                                 hears=self._hears, version=self._version, on_paired=lambda phone: self._changed())
            await server.start()
        except OSError as exc:
            log.warning("phones cannot be served: %s", exc)
            self.problem = "port"
            return
        self._server, self._fingerprint = server, identity.fingerprint
        beacon = Beacon(identity.fingerprint, self._port, self._port)
        try:
            await beacon.start()
            self._beacon = beacon
        except OSError as exc:  # phones still come in by the address they know
            log.warning("phones cannot search for this computer: %s", exc)

    async def _stop(self) -> None:
        self.problem = ""
        self.end_link()
        if self._beacon is not None:
            self._beacon.close()
            self._beacon = None
        if self._server is not None:
            await self._server.close()
            self._server = None

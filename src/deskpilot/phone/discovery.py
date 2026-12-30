"""Tells a phone where this computer is now, when its address has changed.

The phone asks everyone on the network for the computer with a certain certificate. The answer proves
nothing; the certificate does, when the phone connects.
"""

from __future__ import annotations

import asyncio

from deskpilot.phone.address import is_local

#: As much of the fingerprint as tells computers apart.
ID_LENGTH = 16


class Beacon(asyncio.DatagramProtocol):
    def __init__(self, fingerprint: str, port: int, tcp_port: int, host: str = "0.0.0.0") -> None:
        name = fingerprint[:ID_LENGTH]
        self._question = f"deskpilot?1 {name}".encode()
        self._answer = f"deskpilot!1 {name} {tcp_port}".encode()
        self.port, self._host = port, host
        self._transport: asyncio.DatagramTransport | None = None

    async def start(self) -> None:
        """Raises OSError if the port is taken."""
        loop = asyncio.get_running_loop()
        self._transport, _ = await loop.create_datagram_endpoint(lambda: self, local_addr=(self._host, self.port))
        self.port = self._transport.get_extra_info("sockname")[1]

    def close(self) -> None:
        if self._transport is not None:
            self._transport.close()
            self._transport = None

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if data == self._question and is_local(addr[0]) and self._transport is not None:
            self._transport.sendto(self._answer, addr)

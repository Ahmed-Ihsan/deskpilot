"""Tests for the CLI control socket in ``deskpilot.ipc``."""

from __future__ import annotations

import asyncio
import os
import socket
import stat
from pathlib import Path

import pytest

from deskpilot.ipc import (
    AlreadyRunning,
    ControlServer,
    NotRunning,
    send_command,
    send_command_sync,
    socket_path,
)


@pytest.fixture
def sock_path(tmp_path: Path) -> Path:
    return tmp_path / "d.sock"


async def test_ping_replies_ok(sock_path: Path) -> None:
    async with ControlServer({}, path=sock_path):
        assert await send_command("ping", path=sock_path) == "ok"


async def test_sync_and_async_handlers_are_called(sock_path: Path) -> None:
    calls: list[str] = []

    def sync_handler() -> None:
        calls.append("sync")

    async def async_handler() -> None:
        calls.append("async")

    async with ControlServer({"toggle": sync_handler, "stop": async_handler}, path=sock_path):
        assert await send_command("toggle", path=sock_path) == "ok"
        assert await send_command("stop", path=sock_path) == "ok"

    assert calls == ["sync", "async"]


async def test_unknown_command_is_rejected(sock_path: Path) -> None:
    async with ControlServer({}, path=sock_path):
        assert await send_command("bogus", path=sock_path) == "error unknown command"


async def test_handler_exception_is_reported(sock_path: Path) -> None:
    def boom() -> None:
        raise ValueError("nope")

    async with ControlServer({"toggle": boom}, path=sock_path):
        assert await send_command("toggle", path=sock_path) == "error ValueError"


async def test_second_server_raises_already_running(sock_path: Path) -> None:
    async with ControlServer({}, path=sock_path):
        second = ControlServer({}, path=sock_path)
        with pytest.raises(AlreadyRunning):
            await second.start()
        # The first server must still be reachable after the failed start.
        assert await send_command("ping", path=sock_path) == "ok"


async def test_stale_socket_file_is_replaced(sock_path: Path) -> None:
    # Bind a socket and close it without unlinking: leaves a dead socket file.
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stale:
        stale.bind(str(sock_path))
    assert sock_path.exists()

    async with ControlServer({}, path=sock_path):
        assert await send_command("ping", path=sock_path) == "ok"


async def test_close_removes_socket_file(sock_path: Path) -> None:
    server = ControlServer({}, path=sock_path)
    await server.start()
    assert sock_path.exists()

    await server.close()
    assert not sock_path.exists()


async def test_socket_file_mode_is_0600(sock_path: Path) -> None:
    async with ControlServer({}, path=sock_path):
        assert stat.S_IMODE(sock_path.stat().st_mode) == 0o600


async def test_send_command_without_server_raises_not_running(sock_path: Path) -> None:
    with pytest.raises(NotRunning):
        await send_command("toggle", path=sock_path)


def test_send_command_sync_without_server_raises_not_running(sock_path: Path) -> None:
    with pytest.raises(NotRunning):
        send_command_sync("toggle", path=sock_path)


async def test_send_command_sync_reaches_running_server(sock_path: Path) -> None:
    calls: list[str] = []

    async with ControlServer({"toggle": lambda: calls.append("toggle")}, path=sock_path):
        reply = await _run_sync("toggle", sock_path)

    assert reply == "ok"
    assert calls == ["toggle"]


async def _run_sync(cmd: str, path: Path) -> str:
    return await asyncio.to_thread(send_command_sync, cmd, path)


def test_socket_path_respects_xdg_runtime_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert socket_path() == tmp_path / "deskpilot.sock"


def test_socket_path_falls_back_to_tmp_with_uid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert socket_path() == Path(f"/tmp/deskpilot-{os.getuid()}.sock")

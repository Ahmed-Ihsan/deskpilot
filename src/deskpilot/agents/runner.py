"""Runs a command-line agent for one question and streams what it says."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator, Callable
from pathlib import Path

from deskpilot.agents.commands import AGENT_CLIS, AgentCli, Update
from deskpilot.core.ports import AgentError, AgentRequest

log = logging.getLogger(__name__)

#: One output line can hold a whole file that the agent read.
_MAX_LINE = 16 * 1024 * 1024
_CLEANUP_SECONDS = 15.0


class CliAgents:
    """``AgentRunner`` over the installed command-line tools."""

    def __init__(self, timeout_s: float = 300.0,
                 clis: dict[str, Callable[[], AgentCli]] | None = None) -> None:
        self._timeout_s = timeout_s
        self._clis = clis if clis is not None else dict(AGENT_CLIS)

    def available(self, kind: str) -> bool:
        return kind in self._clis and shutil.which(self._clis[kind]().program) is not None

    async def run(self, request: AgentRequest) -> AsyncIterator[Update]:
        """Stream the answer. Raises AgentError. Cancelling stops the agent and its children."""
        cli = self._clis[request.kind]()
        if shutil.which(cli.program) is None:
            raise AgentError(f"{cli.program} is not installed")
        if request.allow_edits and request.folder is None:
            raise AgentError("choose a folder before allowing edits")
        with tempfile.TemporaryDirectory(prefix="deskpilot-", dir=os.environ.get("XDG_RUNTIME_DIR")) as private:
            # In memory (tmpfs) and readable by the user only. It also is the working folder when
            # none was chosen, so the agent has nothing to look around in.
            image = _write_image(request, Path(private))
            work = Path(private) / "work"
            work.mkdir()
            async for update in self._stream(cli, request, image, request.folder or work):
                yield update

    async def _stream(
        self, cli: AgentCli, request: AgentRequest, image: Path | None, folder: Path
    ) -> AsyncIterator[Update]:
        command = cli.command(request, image)
        proc = await asyncio.create_subprocess_exec(
            *command.argv, cwd=folder, env=_environment(command.env), limit=_MAX_LINE,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            start_new_session=True)
        assert proc.stdin and proc.stdout and proc.stderr
        errors = asyncio.create_task(_watch_errors(cli, proc.stderr))
        deadline = asyncio.get_running_loop().time() + self._timeout_s
        try:
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                proc.stdin.write(command.stdin)
                await proc.stdin.drain()
            proc.stdin.close()
            while line := await _next_line(proc.stdout, errors, deadline):
                for update in cli.read_line(line.decode("utf-8", "replace")):
                    yield update
            code = await proc.wait()
            last_error = await errors
            if code != 0:
                raise AgentError(last_error or f"{cli.program} stopped with code {code}")
        except TimeoutError:
            raise AgentError(f"{cli.program} did not finish in {self._timeout_s:.0f} s") from None
        finally:
            errors.cancel()
            _kill_group(proc)
            await proc.wait()
            await _clean_up(cli)


def _write_image(request: AgentRequest, folder: Path) -> Path | None:
    if request.image_b64 is None:
        return None
    path = folder / "screen.png"
    path.write_bytes(base64.b64decode(request.image_b64))
    return path


def _environment(extra: dict[str, str]) -> dict[str, str]:
    # When DeskPilot itself was started from Claude Code, these would make a new run a child of it.
    inherited = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")}
    return {**inherited, **extra}


async def _next_line(stdout: asyncio.StreamReader, errors: asyncio.Task[str], deadline: float) -> bytes:
    """The next output line, b"" at the end. Fails early when the error log says it is hopeless."""
    reading = asyncio.create_task(stdout.readline())
    try:
        waiting = {reading} if errors.done() else {reading, errors}
        while not reading.done():
            left = deadline - asyncio.get_running_loop().time()
            done, waiting = await asyncio.wait(waiting, timeout=max(0, left), return_when=asyncio.FIRST_COMPLETED)
            if not done:
                raise TimeoutError
            if errors in done:
                errors.result()  # raises the AgentError found in the log
                waiting = {reading}
        return reading.result()
    finally:
        reading.cancel()


async def _watch_errors(cli: AgentCli, stderr: asyncio.StreamReader) -> str:
    """Returns the last line of standard error; raises AgentError when one is fatal."""
    last = ""
    while line := await stderr.readline():
        text = line.decode("utf-8", "replace").strip()
        cli.read_error_line(text)
        last = text or last
    return last[-300:]


def _kill_group(proc: asyncio.subprocess.Process) -> None:
    """End the agent and everything it started."""
    if sys.platform == "win32":  # no process groups there
        if proc.returncode is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)


async def _clean_up(cli: AgentCli) -> None:
    argv = cli.cleanup()
    if argv is None:
        return
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL)
        await asyncio.wait_for(proc.wait(), _CLEANUP_SECONDS)
    except (OSError, TimeoutError) as exc:
        log.warning("could not remove the %s session: %s", cli.program, exc)

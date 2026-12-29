"""Ending helper processes, also when the kill switch cancels the step that waits for them."""

from __future__ import annotations

import asyncio
import contextlib


async def end_process(proc: asyncio.subprocess.Process) -> None:
    """Kill ``proc`` if it still runs, and collect it. For a ``finally`` block."""
    if proc.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
    await proc.wait()

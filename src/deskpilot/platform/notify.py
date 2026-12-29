"""Desktop notifications: with one button through ``notify-send``, without one on macOS."""

from __future__ import annotations

import asyncio
import html
import logging

from deskpilot.platform import SYSTEM

log = logging.getLogger(__name__)

_FORGET_AFTER_S = 600.0


async def notify(title: str, body: str, button: str) -> bool:
    """Show a notification; True if the user pressed it or its button. Returns when it is gone."""
    if SYSTEM == "darwin":
        return await _notify_mac(title, body)
    try:
        proc = await asyncio.create_subprocess_exec(
            "notify-send", "--app-name=DeskPilot", "--icon=io.github.deskpilot", f"--action=default={button}",
            f"--action=open={button}", "--", title, html.escape(body, quote=False),  # names in it are untrusted
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    except OSError as exc:
        log.warning("no notification: %s", exc)
        return False
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), _FORGET_AFTER_S)
        return out.decode().strip() in ("default", "open")
    except TimeoutError:
        return False
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


async def _notify_mac(title: str, body: str) -> bool:
    # The words are arguments of the script, never part of it: names in them are untrusted.
    script = ("on run argv", "display notification (item 2 of argv) with title (item 1 of argv)", "end run")
    try:
        proc = await asyncio.create_subprocess_exec(
            "/usr/bin/osascript", *(part for line in script for part in ("-e", line)), title, body,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await proc.wait()
    except OSError as exc:
        log.warning("no notification: %s", exc)
    return False

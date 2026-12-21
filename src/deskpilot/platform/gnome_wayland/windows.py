"""Focused window via AT-SPI (HLD §4.8: no input inside settings or security apps).

The project venv has no PyGObject, so a tiny helper runs under the system Python, which
ships the Atspi bindings on Fedora. GTK and Qt apps register with AT-SPI; Electron and
Chromium apps usually do not, and then the window is reported as unknown (None).
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import subprocess

from deskpilot.platform.base import WindowInfo, WindowSource

log = logging.getLogger(__name__)

SYSTEM_PYTHON = "/usr/bin/python3"

_HELPER = r"""
import json, gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi
desktop = Atspi.get_desktop(0)
found = None
for i in range(desktop.get_child_count()):
    app = desktop.get_child_at_index(i)
    if app is None:
        continue
    for j in range(app.get_child_count()):
        win = app.get_child_at_index(j)
        if win is not None and win.get_state_set().contains(Atspi.StateType.ACTIVE):
            found = {"app": app.get_name() or "", "title": win.get_name() or ""}
            break
    if found:
        break
print(json.dumps(found))
"""


def parse_helper_output(stdout: bytes) -> WindowInfo | None:
    """Turn the helper's JSON line into a WindowInfo (None if empty or malformed)."""
    try:
        data = json.loads(stdout.decode("utf-8", "replace").strip() or "null")
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("app"), str):
        return None
    return WindowInfo(app=data["app"], title=str(data.get("title", "")))


class AtspiWindowSource(WindowSource):
    def __init__(self, python: str = SYSTEM_PYTHON, timeout: float = 2.0) -> None:
        self._python = python
        self._timeout = timeout

    @staticmethod
    def available(python: str = SYSTEM_PYTHON) -> bool:
        return shutil.which(python) is not None

    def active_window_blocking(self, timeout: float = 0.5) -> WindowInfo | None:
        """Same as active_window, for the hotkey handler: it must read the window in front
        *before* the popup is shown and takes focus, so it cannot wait for the event loop."""
        try:
            proc = subprocess.run(
                [self._python, "-I", "-c", _HELPER],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.debug("AT-SPI helper failed: %s", exc)
            return None
        return parse_helper_output(proc.stdout) if proc.returncode == 0 else None

    async def active_window(self) -> WindowInfo | None:
        try:
            proc = await asyncio.create_subprocess_exec(
                self._python, "-I", "-c", _HELPER,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError as exc:
            log.debug("AT-SPI helper could not start: %s", exc)
            return None
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), self._timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            log.debug("AT-SPI helper timed out")
            return None
        if proc.returncode != 0:
            return None
        return parse_helper_output(stdout)

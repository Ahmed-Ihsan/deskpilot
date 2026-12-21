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
from collections.abc import Callable, Sequence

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


#: Prints the focused window as a JSON line whenever it changes (null: unknown, e.g. a browser).
#: Windows of the skipped apps print nothing, so the last line is the window the user came from.
_WATCH_HELPER = r"""
import json, sys, time, gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib
skip, every = set(sys.argv[2:]), float(sys.argv[1])
context = GLib.MainContext.default()
last = "unset"
while True:
    while context.iteration(False):  # deliver state changes to the Atspi cache
        pass
    found = None
    try:
        desktop = Atspi.get_desktop(0)
        for i in range(desktop.get_child_count()):
            app = desktop.get_child_at_index(i)
            for j in range(app.get_child_count() if app is not None else 0):
                win = app.get_child_at_index(j)
                if win is not None and win.get_state_set().contains(Atspi.StateType.ACTIVE):
                    found = {"app": app.get_name() or "", "title": win.get_name() or ""}
    except GLib.Error:
        pass  # an app quit while it was being read
    line = json.dumps(found)
    if (found is None or found["app"] not in skip) and line != last:
        print(line, flush=True)
        last = line
    time.sleep(every)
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


class FrontWindowWatcher:
    """Follows the focused window while the popup is open.

    The popup keeps the user's place in the chat while they switch windows, so the window read
    when it opened goes stale. ``on_change`` gets each new window, or None when the one in front
    is unknown.
    """

    def __init__(
        self,
        on_change: Callable[[WindowInfo | None], None],
        skip_apps: Sequence[str],
        python: str = SYSTEM_PYTHON,
        interval: float = 0.3,
    ) -> None:
        self._on_change = on_change
        self._skip_apps = tuple(skip_apps)
        self._python = python
        self._interval = interval

    async def run(self) -> None:
        """Watch until cancelled. Returns early if the helper cannot run."""
        try:
            proc = await asyncio.create_subprocess_exec(
                self._python, "-I", "-c", _WATCH_HELPER, str(self._interval), *self._skip_apps,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError as exc:
            log.debug("window watcher could not start: %s", exc)
            return
        try:
            assert proc.stdout is not None
            while line := await proc.stdout.readline():
                self._on_change(parse_helper_output(line))
        finally:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()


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

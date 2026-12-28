"""The parts that macOS and Windows share."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Protocol

from PIL import Image, ImageGrab

from deskpilot.platform.base import (
    PermissionDenied,
    PlatformError,
    RawFrame,
    ScreenSource,
    UiElement,
    UiSnapshot,
    UiTree,
    WindowInfo,
    WindowSource,
    WindowText,
)

log = logging.getLogger(__name__)

_TIMEOUT_S = 8.0


class ScreenAccess(Protocol):
    """May DeskPilot look at the screen?"""

    #: whether a permission given now only counts after a restart
    needs_restart: bool

    def granted(self) -> bool: ...

    def request(self) -> None:
        """Ask for it. Called only when the user pressed the button."""


class DesktopScreen(ScreenSource):
    """The main display, through Pillow. It holds one picture at a time."""

    def __init__(
        self,
        access: ScreenAccess,
        logical_size: Callable[[], tuple[int, int]],
        grab: Callable[[], Image.Image] = ImageGrab.grab,
    ) -> None:
        self._access = access
        self._logical_size = logical_size
        self._grab = grab

    async def start(self) -> None:
        self._check()

    def _check(self) -> None:
        # Without permission macOS gives a picture of the empty desktop instead of an error.
        if not self._access.granted():
            raise PermissionDenied("DeskPilot may not look at the screen")

    async def grab(self) -> RawFrame:
        self._check()
        size = self._logical_size()
        try:
            image = await asyncio.wait_for(asyncio.to_thread(self._grab), _TIMEOUT_S)
        except TimeoutError as exc:
            raise PlatformError("screen capture timed out") from exc
        except Exception as exc:  # noqa: BLE001 - Pillow raises OSError, ValueError and process errors here
            raise PlatformError(f"screen capture failed: {exc}") from exc
        return RawFrame(image=image, logical_size=size if all(size) else image.size)


class FrontApp(WindowSource):
    """The application in front. Subclasses read it; it takes well under a millisecond."""

    def read(self) -> WindowInfo | None:
        raise NotImplementedError

    def active_window_blocking(self) -> WindowInfo | None:
        try:
            return self.read()
        except Exception:  # noqa: BLE001 - unknown is an answer too
            log.exception("could not read the application in front")
            return None

    async def active_window(self) -> WindowInfo | None:
        return self.active_window_blocking()


class FrontAppWatcher:
    """Tells which application the user turns to while the window is open."""

    def __init__(self, source: FrontApp, on_change: Callable[[WindowInfo | None], None], every: float = 0.5) -> None:
        self._source = source
        self._on_change = on_change
        self._every = every

    async def run(self) -> None:
        last: object = self
        while True:
            window = self._source.active_window_blocking()
            if window != last:
                last = window
                self._on_change(window)
            await asyncio.sleep(self._every)


class FrontAppText(UiTree):
    """Only the name of the window in front: the picture has to say the rest.

    The name matters by itself: nothing of a password manager may go to an outside agent.
    """

    async def snapshot(self, app_hint: str | None = None) -> UiSnapshot | None:
        return None

    async def read_window(self, app_hint: str | None = None, title_hint: str | None = None) -> WindowText | None:
        return WindowText(app_hint, title_hint or "", ()) if app_hint else None

    async def press(self, element: UiElement) -> None:
        raise PlatformError("controlling the desktop is not available on this system")

    async def set_text(self, element: UiElement, text: str) -> None:
        raise PlatformError("controlling the desktop is not available on this system")

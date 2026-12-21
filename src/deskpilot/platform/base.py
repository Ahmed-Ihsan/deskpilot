"""OS abstraction layer (HLD §3.2 principle 3).

Capture, input and global shortcuts live behind these interfaces. The GNOME/Wayland
implementation is in ``platform.gnome_wayland``; the fakes below are for tests and
the headless CLI.
"""

from __future__ import annotations

import abc
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from PIL import Image

Button = Literal["left", "right"]


class PlatformError(RuntimeError):
    """A platform service failed (portal denied, PipeWire error, ...)."""


class PermissionDenied(PlatformError):
    """The user refused the portal permission dialog."""


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int


@dataclass
class RawFrame:
    """One frame as captured, before resizing.

    ``image`` is in buffer pixels; ``logical_size`` is the stream's logical size from
    ScreenCast (``size`` property). They differ under fractional scaling, and input
    coordinates are always in logical units.
    """

    image: Image.Image
    logical_size: tuple[int, int]
    stream_id: int = 0


@dataclass
class Frame:
    """A frame ready to send to the model.

    ``image`` is the resized image sent to the model. ``scale`` is sent-image pixels
    per logical pixel, so ``logical = image_xy / scale``.
    """

    image: Image.Image
    scale: float
    logical_size: tuple[int, int]
    stream_id: int = 0
    excluded: list[Rect] = field(default_factory=list)

    @property
    def size(self) -> tuple[int, int]:
        return self.image.size


class ScreenSource(abc.ABC):
    @abc.abstractmethod
    async def start(self) -> None:
        """Acquire permission / open the stream. May raise PermissionDenied."""

    @abc.abstractmethod
    async def grab(self) -> RawFrame:
        """Return the latest frame."""

    async def close(self) -> None:  # noqa: B027 - optional hook
        """Release resources."""


class InputSink(abc.ABC):
    """Pointer/keyboard injection. Coordinates are stream logical coordinates."""

    @abc.abstractmethod
    async def click(self, x: float, y: float, button: Button = "left", count: int = 1) -> None: ...

    @abc.abstractmethod
    async def scroll(self, direction: Literal["up", "down"], x: float | None = None, y: float | None = None) -> None: ...

    @abc.abstractmethod
    async def key(self, combo: str) -> None:
        """Press a combo such as ``ctrl+l``, ``Return`` or ``alt+F4``."""

    @abc.abstractmethod
    async def type_text(self, text: str) -> None: ...

    @abc.abstractmethod
    async def open_app(self, app: str) -> None: ...


Callback = Callable[[], Awaitable[None] | None]


@dataclass(frozen=True)
class WindowInfo:
    """The focused window: ``app`` is the toolkit's application name (e.g. gnome-control-center)."""

    app: str
    title: str


class WindowSource(abc.ABC):
    """Reports the focused window, when the desktop can tell (AT-SPI on GNOME)."""

    @abc.abstractmethod
    async def active_window(self) -> WindowInfo | None:
        """The focused window, or None when it is unknown. Must not raise."""


class FakeWindowSource(WindowSource):
    def __init__(self, window: WindowInfo | None = None) -> None:
        self.window = window

    async def active_window(self) -> WindowInfo | None:
        return self.window


class HotkeySource(abc.ABC):
    @abc.abstractmethod
    async def start(self, on_toggle: Callback, on_stop: Callback,
                    on_toggle_release: Callback | None = None) -> None:
        """Register shortcuts; call ``on_toggle`` / ``on_stop`` when pressed and
        ``on_toggle_release`` when the toggle keys are released (if the desktop reports it)."""

    async def close(self) -> None:  # noqa: B027
        """Unregister."""


# ------------------------------------------------------------------- fakes

class FakeScreenSource(ScreenSource):
    """Returns the given images in turn; repeats the last one."""

    def __init__(self, images: list[Image.Image], logical_size: tuple[int, int] | None = None) -> None:
        if not images:
            raise ValueError("need at least one image")
        self._images = images
        self._logical = logical_size
        self._i = 0
        self.started = False

    async def start(self) -> None:
        self.started = True

    async def grab(self) -> RawFrame:
        img = self._images[min(self._i, len(self._images) - 1)]
        self._i += 1
        return RawFrame(image=img, logical_size=self._logical or img.size)


class FakeInputSink(InputSink):
    """Records every call as a tuple in ``calls``."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def click(self, x, y, button="left", count=1):
        self.calls.append(("click", round(x), round(y), button, count))

    async def scroll(self, direction, x=None, y=None):
        self.calls.append(("scroll", direction))

    async def key(self, combo):
        self.calls.append(("key", combo))

    async def type_text(self, text):
        self.calls.append(("type", text))

    async def open_app(self, app):
        self.calls.append(("open_app", app))


class NullHotkeySource(HotkeySource):
    async def start(self, on_toggle, on_stop, on_toggle_release=None) -> None:
        return None

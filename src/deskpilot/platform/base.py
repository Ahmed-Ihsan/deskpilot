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

APP_ID = "io.github.deskpilot"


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
    #: the encoded image, kept because a prepared screen is sent twice
    png_b64: str | None = field(default=None, repr=False, compare=False)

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

    def app_id(self, app: str) -> str | None:
        """The id of the application ``open_app`` would start; None if unknown."""
        return None


Callback = Callable[[], Awaitable[None] | None]


@dataclass(frozen=True)
class WindowInfo:
    """The focused window: ``app`` is the toolkit's application name (e.g. gnome-control-center)."""

    app: str
    title: str


#: DeskPilot's popup and the frame Mutter draws around it, as AT-SPI application names.
OWN_WINDOW_APPS: frozenset[str] = frozenset({"deskpilot", "mutter-x11-frames"})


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


@dataclass(frozen=True)
class UiElement:
    """One actionable element of a window's accessibility tree (AT-SPI on Linux).

    ``id`` is only valid for the snapshot it came from. ``path`` (child indexes from the
    application object) and ``pid`` let the backend find the element again; ``role`` and
    ``name`` are re-checked before acting so a changed UI fails instead of hitting another
    element. Names and text are screen data: untrusted.
    """

    id: int
    role: str
    name: str
    app: str
    pid: int
    path: tuple[int, ...]
    actions: tuple[str, ...] = ()
    editable: bool = False
    text: str | None = None
    #: a multi-line field (a document body): set_text would replace all of it
    multi_line: bool = False

    @property
    def is_password(self) -> bool:
        return self.role == "password text"

    def describe(self) -> str:
        """Short label for the approval card and the audit log, e.g. ``button "7"``."""
        return f'{self.role} "{self.name}"' if self.name else self.role


@dataclass(frozen=True)
class UiSnapshot:
    """The actionable elements of one window, numbered from 1."""

    app: str
    title: str
    elements: tuple[UiElement, ...]

    def get(self, element_id: int | None) -> UiElement | None:
        if element_id is None:
            return None
        for element in self.elements:
            if element.id == element_id:
                return element
        return None


@dataclass(frozen=True)
class WindowNode:
    """One showing node of a window's accessibility tree. Name and text are untrusted."""

    role: str
    name: str = ""
    text: str | None = None
    states: tuple[str, ...] = ()


@dataclass(frozen=True)
class WindowText:
    """What the front window says about itself, for answering questions about it."""

    app: str
    title: str
    nodes: tuple[WindowNode, ...]
    #: a long text was cut (only the part around the cursor is included)
    truncated: bool = False


class UiTree(abc.ABC):
    """Reads a window's elements and acts on them without screen coordinates.

    On Wayland the accessibility bus reports no screen positions, so elements are acted on
    through their own interfaces (press = the element's default action, set_text = its
    editable text), never by turning them into pointer clicks.
    """

    @abc.abstractmethod
    async def snapshot(self, app_hint: str | None = None) -> UiSnapshot | None:
        """Elements of the focused window (or of ``app_hint``'s window when nothing usable
        has focus). None when no window is known. Must not raise."""

    async def read_window(
        self, app_hint: str | None = None, title_hint: str | None = None
    ) -> WindowText | None:
        """The text of the same window, read-only. None when unavailable. Must not raise."""
        return None

    @abc.abstractmethod
    async def press(self, element: UiElement) -> None:
        """Run the element's default action. Raises PlatformError if it is gone or changed."""

    @abc.abstractmethod
    async def set_text(self, element: UiElement, text: str) -> None:
        """Replace the element's text and check it reads back. Raises PlatformError."""


class FakeUiTree(UiTree):
    """Returns the given snapshot; records press/set_text calls in ``calls``."""

    def __init__(self, snapshot: UiSnapshot | None = None, fail: str | None = None) -> None:
        self.current = snapshot
        self.fail = fail
        self.calls: list[tuple] = []
        self.hints: list[str | None] = []
        self.window_text: WindowText | None = None

    async def read_window(
        self, app_hint: str | None = None, title_hint: str | None = None
    ) -> WindowText | None:
        self.hints.append(app_hint)
        return self.window_text

    async def snapshot(self, app_hint: str | None = None) -> UiSnapshot | None:
        self.hints.append(app_hint)
        return self.current

    async def press(self, element: UiElement) -> None:
        if self.fail:
            raise PlatformError(self.fail)
        self.calls.append(("press", element.id))

    async def set_text(self, element: UiElement, text: str) -> None:
        if self.fail:
            raise PlatformError(self.fail)
        self.calls.append(("set_text", element.id, text))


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

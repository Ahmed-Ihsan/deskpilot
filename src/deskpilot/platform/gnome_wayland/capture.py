"""Screen frames from the portal's PipeWire stream (HLD §4.5).

Each ``grab()`` runs a one-shot GStreamer pipeline from the *system* GStreamer
(``pipewiresrc`` → PNG on stdout) with the portal's PipeWire fd passed in. Only the
latest frame is ever held, in memory; nothing is written to disk.
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import shutil

from PIL import Image

from deskpilot.platform.base import PlatformError, RawFrame, ScreenSource
from deskpilot.platform.gnome_wayland.portal_session import RemoteDesktopSession
from deskpilot.platform.process import end_process

log = logging.getLogger(__name__)

_SYSTEM_GST = "/usr/bin/gst-launch-1.0"
# Variables from Python distributions (e.g. Anaconda) that break the system GStreamer.
_SCRUB_ENV = ("LD_LIBRARY_PATH", "GST_PLUGIN_PATH", "GST_PLUGIN_SYSTEM_PATH",
              "GST_PLUGIN_SCANNER", "GST_REGISTRY", "PYTHONHOME", "PYTHONPATH")


def gst_binary() -> str:
    if os.path.exists(_SYSTEM_GST):
        return _SYSTEM_GST
    found = shutil.which("gst-launch-1.0")
    if not found:
        raise PlatformError("gst-launch-1.0 not found; install gstreamer1 and gstreamer1-plugin-pipewire")
    return found


def pipeline_args(fd: int, node_id: int) -> list[str]:
    return [
        gst_binary(), "-q",
        "pipewiresrc", f"fd={fd}", f"path={node_id}", "always-copy=true", "do-timestamp=true",
        "!", "videoconvert",
        "!", "pngenc", "snapshot=true", "compression-level=1",
        "!", "fdsink", "fd=1",
    ]


class PortalScreenSource(ScreenSource):
    def __init__(self, session: RemoteDesktopSession, timeout_s: float = 5.0) -> None:
        self.session = session
        self.timeout_s = timeout_s

    async def start(self) -> None:
        await self.session.start()

    async def grab(self) -> RawFrame:
        stream = self.session.stream(0)
        fd = await self.session.pipewire_fd()
        env = {k: v for k, v in os.environ.items() if k not in _SCRUB_ENV}
        proc = await asyncio.create_subprocess_exec(
            *pipeline_args(fd, stream.node_id),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            pass_fds=(fd,), env=env,
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(), self.timeout_s)
        except TimeoutError as exc:
            raise PlatformError("screen capture timed out (no frame from PipeWire)") from exc
        finally:
            await end_process(proc)
        if proc.returncode != 0 or not out:
            raise PlatformError(f"screen capture failed: {err.decode(errors='replace').strip()[:300]}")
        image = Image.open(io.BytesIO(out))
        image.load()
        logical = stream.logical_size if all(stream.logical_size) else image.size
        return RawFrame(image=image, logical_size=logical, stream_id=0)

    async def close(self) -> None:
        await self.session.close()


class FileScreenSource(ScreenSource):
    """A fixed screenshot from disk (headless CLI ``--image``)."""

    def __init__(self, path: str) -> None:
        self.path = path

    async def start(self) -> None:
        if not os.path.exists(self.path):
            raise PlatformError(f"image not found: {self.path}")

    async def grab(self) -> RawFrame:
        image = Image.open(self.path)
        image.load()
        return RawFrame(image=image, logical_size=image.size)

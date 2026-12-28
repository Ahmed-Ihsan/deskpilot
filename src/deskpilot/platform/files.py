"""A screenshot from a file, for the headless commands."""

from __future__ import annotations

import os

from PIL import Image

from deskpilot.platform.base import PlatformError, RawFrame, ScreenSource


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

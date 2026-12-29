"""Frame preparation and coordinate mapping (HLD §4.5, §4.9).

The model sees a resized, privacy-masked PNG of the screen. Its coordinates are in
sent-image pixels; input injection needs stream logical coordinates. This module
owns the conversion between the two.
"""

from __future__ import annotations

import base64
import hashlib
import io
import math
from collections.abc import Sequence

import numpy as np
from PIL import Image, ImageDraw

from deskpilot.platform.base import Frame, RawFrame, Rect

_MIN_MAX_SIDE = 16
_DIFF_GRID = (64, 36)


def prepare_frame(
    raw: RawFrame,
    max_side: int = 1280,
    exclude: Sequence[Rect] = (),
) -> Frame:
    """Convert a captured frame into the image sent to the model.

    ``exclude`` rectangles are in logical coordinates and are blacked out, so the
    agent's own popup is not shown to the model.
    """
    _validate_max_side(max_side)
    logical_w, logical_h = raw.logical_size
    image = raw.image.convert("RGB")
    _black_out(image, exclude, logical_w, logical_h)
    image = _resize_longest_side(image, max_side)
    scale = image.width / logical_w
    return Frame(
        image=image,
        scale=scale,
        logical_size=raw.logical_size,
        stream_id=raw.stream_id,
        excluded=list(exclude),
    )


def image_to_logical(frame: Frame, x: float, y: float) -> tuple[float, float]:
    """Map a point in the sent image to logical coordinates, clamped to the screen."""
    logical_w, logical_h = frame.logical_size
    lx = _clamp(x / frame.scale, 0.0, float(logical_w - 1))
    ly = _clamp(y / frame.scale, 0.0, float(logical_h - 1))
    return lx, ly


def logical_to_image(frame: Frame, x: float, y: float) -> tuple[int, int]:
    """Map a logical point to the sent image, rounded and clamped to its bounds."""
    width, height = frame.image.size
    ix = _clamp(round(x * frame.scale), 0, width - 1)
    iy = _clamp(round(y * frame.scale), 0, height - 1)
    return int(ix), int(iy)


def frame_to_png_b64(frame: Frame) -> str:
    """PNG-encode the sent image in memory and return it as base64 ASCII."""
    if frame.png_b64 is None:
        buffer = io.BytesIO()
        frame.image.save(buffer, format="PNG")
        frame.png_b64 = base64.b64encode(buffer.getvalue()).decode("ascii")
    return frame.png_b64


def image_hash(frame: Frame) -> str:
    """Identifies the picture itself. ``id(frame)`` does not: Python uses it again for later frames."""
    digest = hashlib.sha256(repr(frame.image.size).encode())
    digest.update(frame.image.tobytes())
    return f"image:{digest.hexdigest()}"


def thumbnail_png(frame: Frame, size: tuple[int, int] = (160, 100)) -> bytes:
    """A small PNG of the sent image, for showing which screen is meant."""
    small = frame.image.copy()
    small.thumbnail(size)
    buffer = io.BytesIO()
    small.save(buffer, format="PNG")
    return buffer.getvalue()


def point_preview(frame: Frame, x: float, y: float, size: tuple[int, int] = (320, 200)) -> bytes:
    """PNG crop of the sent image centred on (x, y) with a red ring and crosshair.

    The crop is shifted to stay inside the image, so the marker is not always centred.
    """
    width, height = frame.image.size
    cw, ch = min(size[0], width), min(size[1], height)
    left = int(_clamp(round(x - cw / 2), 0, width - cw))
    top = int(_clamp(round(y - ch / 2), 0, height - ch))
    crop = frame.image.crop((left, top, left + cw, top + ch)).convert("RGB")
    mx, my = x - left, y - top
    draw = ImageDraw.Draw(crop)
    for radius, colour in ((14, (255, 255, 255)), (12, (230, 30, 30))):
        draw.ellipse((mx - radius, my - radius, mx + radius, my + radius), outline=colour, width=3)
    draw.line((mx - 20, my, mx + 20, my), fill=(230, 30, 30), width=1)
    draw.line((mx, my - 20, mx, my + 20), fill=(230, 30, 30), width=1)
    buffer = io.BytesIO()
    crop.save(buffer, format="PNG")
    return buffer.getvalue()


#: A thumbnail cell counts as changed when its gray level moves more than this ...
_CELL_DELTA = 0.08
#: ... and the frames differ when at least this share of cells changed (12 of 64x36).
_CHANGED_SHARE = 0.005


def frames_differ(a: Frame, b: Frame, threshold: float = 0.005) -> bool:
    """Return True when two frames differ by more than ``threshold`` on average,
    or when a small area changed clearly (a new dark window on a dark desktop barely
    moves the average). A clock tick or the cursor stays under both limits.

    Both frames are compared as small grayscale thumbnails, so their sizes may differ.
    """
    diff = np.abs(_thumbnail(a) - _thumbnail(b))
    return float(diff.mean()) > threshold or float((diff > _CELL_DELTA).mean()) >= _CHANGED_SHARE


def changed_share(a: Frame, b: Frame) -> float:
    """Share (0-1) of thumbnail cells that clearly changed between two frames."""
    return float((np.abs(_thumbnail(a) - _thumbnail(b)) > _CELL_DELTA).mean())


# ----------------------------------------------------------------- helpers

def _validate_max_side(max_side: int) -> None:
    if max_side < _MIN_MAX_SIDE:
        raise ValueError(f"max_side must be >= {_MIN_MAX_SIDE}, got {max_side}")


def _black_out(image: Image.Image, exclude: Sequence[Rect], logical_w: int, logical_h: int) -> None:
    """Fill each logical-coordinate rect with black, in place on ``image``."""
    if not exclude:
        return
    ratio_x = image.width / logical_w
    ratio_y = image.height / logical_h
    draw = ImageDraw.Draw(image)
    for rect in exclude:
        box = _rect_to_buffer_box(rect, ratio_x, ratio_y, image.size)
        if box is not None:
            draw.rectangle(box, fill=(0, 0, 0))


def _rect_to_buffer_box(
    rect: Rect,
    ratio_x: float,
    ratio_y: float,
    size: tuple[int, int],
) -> tuple[int, int, int, int] | None:
    """Convert a logical rect to an inclusive pixel box clipped to the image."""
    width, height = size
    x0 = max(0, math.floor(rect.x * ratio_x))
    y0 = max(0, math.floor(rect.y * ratio_y))
    x1 = min(width, math.ceil((rect.x + rect.w) * ratio_x))
    y1 = min(height, math.ceil((rect.y + rect.h) * ratio_y))
    if x1 <= x0 or y1 <= y0:
        return None
    return x0, y0, x1 - 1, y1 - 1


def _resize_longest_side(image: Image.Image, max_side: int) -> Image.Image:
    """Shrink so the longest side is at most ``max_side``. Never upscales."""
    longest = max(image.size)
    if longest <= max_side:
        return image
    factor = max_side / longest
    new_size = (
        max(1, round(image.width * factor)),
        max(1, round(image.height * factor)),
    )
    return image.resize(new_size, Image.Resampling.LANCZOS)


def _thumbnail(frame: Frame) -> np.ndarray:
    """Grayscale 64x36 thumbnail as floats in [0, 1]."""
    gray = frame.image.convert("L").resize(_DIFF_GRID)
    return np.asarray(gray, dtype=np.float64) / 255.0


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))

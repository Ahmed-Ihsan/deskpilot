from __future__ import annotations

import base64
import io

import pytest
from PIL import Image, ImageDraw

from deskpilot.core.coords import (
    frame_to_png_b64,
    frames_differ,
    image_to_logical,
    logical_to_image,
    prepare_frame,
)
from deskpilot.platform.base import Frame, RawFrame, Rect


def _white(size: tuple[int, int]) -> Image.Image:
    return Image.new("RGB", size, (255, 255, 255))


def _raw(buffer_size: tuple[int, int], logical_size: tuple[int, int]) -> RawFrame:
    return RawFrame(image=_white(buffer_size), logical_size=logical_size)


def test_1080p_unscaled_is_resized_to_1280_wide() -> None:
    frame = prepare_frame(_raw((1920, 1080), (1920, 1080)))

    assert frame.image.size == (1280, 720)
    assert frame.scale == pytest.approx(2 / 3)


def test_image_to_logical_round_trip() -> None:
    frame = prepare_frame(_raw((1920, 1080), (1920, 1080)))

    assert image_to_logical(frame, 640, 360) == pytest.approx((960, 540))
    assert logical_to_image(frame, 960, 540) == (640, 360)


def test_fractional_scaling_resizes_to_max_side_and_scale_uses_logical_width() -> None:
    frame = prepare_frame(_raw((2880, 1620), (1920, 1080)))

    assert frame.image.size == (1280, 720)
    assert frame.scale == pytest.approx(1280 / 1920)
    assert frame.logical_size == (1920, 1080)


def test_exclude_rect_in_logical_units_is_blacked_out_in_buffer() -> None:
    # Buffer is 1.5x logical. Logical (960, 540, 480, 270) maps to buffer
    # (1440, 810)-(2160, 1215), i.e. sent image (640, 360)-(960, 608).
    exclude = [Rect(x=960, y=540, w=480, h=270)]
    frame = prepare_frame(_raw((2880, 1620), (1920, 1080)), exclude=exclude)

    inside = frame.image.getpixel((800, 480))
    outside = frame.image.getpixel((100, 100))

    assert inside == (0, 0, 0)
    assert outside == (255, 255, 255)
    assert frame.excluded == exclude


def test_small_image_is_not_upscaled() -> None:
    frame = prepare_frame(_raw((800, 600), (800, 600)))

    assert frame.image.size == (800, 600)
    assert frame.scale == pytest.approx(1.0)


def test_clamps_out_of_range_coordinates() -> None:
    frame = prepare_frame(_raw((1920, 1080), (1920, 1080)))

    assert image_to_logical(frame, -50, 99999) == pytest.approx((0.0, 1079.0))
    assert logical_to_image(frame, -10, 99999) == (0, 719)


def test_png_base64_decodes_to_same_size() -> None:
    frame = prepare_frame(_raw((1920, 1080), (1920, 1080)))

    encoded = frame_to_png_b64(frame)
    decoded = Image.open(io.BytesIO(base64.b64decode(encoded)))

    assert isinstance(encoded, str)
    assert decoded.format == "PNG"
    assert decoded.size == frame.image.size


def test_frames_differ_false_for_identical_frames() -> None:
    frame = prepare_frame(_raw((800, 600), (800, 600)))

    assert frames_differ(frame, frame) is False


def test_frames_differ_true_after_drawing_large_rectangle() -> None:
    before = prepare_frame(_raw((800, 600), (800, 600)))
    changed_image = _white((800, 600))
    ImageDraw.Draw(changed_image).rectangle([100, 100, 500, 400], fill=(0, 0, 0))
    after = Frame(image=changed_image, scale=1.0, logical_size=(800, 600))

    assert frames_differ(before, after) is True


def test_frames_differ_handles_different_sizes() -> None:
    large = prepare_frame(_raw((2880, 1620), (1920, 1080)))
    small = prepare_frame(_raw((800, 600), (800, 600)))

    assert frames_differ(large, small) is False


def _grey_frame(draw=None) -> Frame:
    image = Image.new("RGB", (1920, 1080), (58, 58, 58))
    if draw:
        draw(ImageDraw.Draw(image))
    return Frame(image=image, scale=1.0, logical_size=(1920, 1080))


def test_frames_differ_sees_a_small_dark_window_on_a_dark_desktop() -> None:
    """Live case: Calculator (360x610, dark theme) opening over a grey screen."""
    def window(d):
        d.rectangle([780, 300, 1140, 910], fill=(44, 44, 48))
        d.rectangle([1064, 820, 1128, 910], fill=(230, 97, 0))  # the orange '=' key
        for x in range(790, 1060, 68):
            d.rectangle([x, 680, x + 60, 720], fill=(90, 90, 94))

    assert frames_differ(_grey_frame(), _grey_frame(window)) is True


def test_frames_differ_ignores_a_clock_tick_and_the_cursor() -> None:
    def clock_and_cursor(d):
        d.text((900, 8), "4:27 PM", fill=(255, 255, 255))
        d.polygon([(810, 445), (810, 465), (822, 458)], fill=(255, 255, 255))

    assert frames_differ(_grey_frame(), _grey_frame(clock_and_cursor)) is False


@pytest.mark.parametrize("max_side", [0, 1, 15])
def test_max_side_below_16_is_rejected(max_side: int) -> None:
    with pytest.raises(ValueError):
        prepare_frame(_raw((800, 600), (800, 600)), max_side=max_side)


def test_max_side_16_is_accepted() -> None:
    frame = prepare_frame(_raw((800, 600), (800, 600)), max_side=16)

    assert frame.image.size == (16, 12)

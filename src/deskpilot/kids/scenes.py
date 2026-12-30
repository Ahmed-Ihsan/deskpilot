"""Little films for electronics, chemistry and 3D printing, drawn on a sheet of 500 by 270 whose floor is at 216."""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient

BLUE, DEEP, LINE, INK = "#1a3b9d", "#12296f", "#c5d3f3", "#16224a"
RED, GREEN, YELLOW, SKY = "#e5484d", "#2fae5c", "#ffc53d", "#4c97ff"
WIDE, HIGH, FLOOR = 500.0, 270.0, 216.0
_Q = QPointF


def soft(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def part(t: float, start: float, end: float) -> float:
    return soft((t - start) / (end - start))


def _pen(color: str, wide: float = 3) -> QPen:
    return QPen(QColor(color), wide, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)


def _shape(p: QPainter, path: QPainterPath | QPolygonF | QRectF, fill: str | QColor | None, line: str | None = DEEP, wide: float = 2,
           round_: float = 0) -> None:
    p.setPen(_pen(line, wide) if line else Qt.PenStyle.NoPen)
    p.setBrush(QColor(fill) if fill is not None else Qt.BrushStyle.NoBrush)
    if isinstance(path, QRectF):
        p.drawRoundedRect(path, round_, round_)
    elif isinstance(path, QPolygonF):
        p.drawPolygon(path)
    else:
        p.drawPath(path)


def _dot(p: QPainter, at: QPointF, r: float, fill: str | QColor, line: str | None = None, wide: float = 2) -> None:
    p.setPen(_pen(line, wide) if line else Qt.PenStyle.NoPen)
    p.setBrush(QColor(fill))
    p.drawEllipse(at, r, r)


def _wire(p: QPainter, points: Sequence[tuple[float, float]], color: str = BLUE, wide: float = 4) -> None:
    p.setPen(_pen(color, wide))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolyline(QPolygonF([_Q(*point) for point in points]))


def _text(p: QPainter, words: str, x: float, y: float, size: int = 18, color: str = BLUE) -> None:
    font = QFont(p.font())
    font.setPixelSize(size)
    font.setWeight(QFont.Weight.Bold)
    p.setFont(font)
    p.setPen(QColor(color))
    if not any("\u0600" <= sign <= "\u06ff" for sign in words):  # formulas and numbers read from the left
        words = f"\u2066{words}\u2069"
    p.drawText(QRectF(x - 180, y - 30, 360, 60), Qt.AlignmentFlag.AlignCenter, words)


def _glow(p: QPainter, at: QPointF, r: float, color: str) -> None:
    light = QRadialGradient(at, r)
    start, end = QColor(color), QColor(color)
    start.setAlphaF(0.55)
    end.setAlphaF(0)
    light.setColorAt(0, start)
    light.setColorAt(1, end)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(light)
    p.drawEllipse(at, r, r)


# ---------------------------------------------------------------- electronics

def _led(p: QPainter, x: float, y: float, on: bool, color: str = RED, legs: bool = True) -> None:
    """The dome with its long leg on the right; (x, y) is where the legs leave it."""
    if on:
        _glow(p, _Q(x, y - 20), 58, color)
    if legs:
        _wire(p, [(x + 8, y), (x + 8, y + 26)], "#8b98b8", 3)
        _wire(p, [(x - 8, y), (x - 8, y + 18)], "#8b98b8", 3)
    dome = QPainterPath(_Q(x - 16, y))
    dome.lineTo(x - 16, y - 20)
    dome.arcTo(QRectF(x - 16, y - 38, 32, 34), 180, -180)
    dome.lineTo(x + 16, y)
    dome.closeSubpath()
    body = QColor(color)
    _shape(p, dome, body if on else body.lighter(155), DEEP)
    _shape(p, QRectF(x - 19, y - 5, 38, 7), body if on else body.lighter(140), DEEP, 2, 2)


def _resistor(p: QPainter, x: float, y: float) -> None:
    _shape(p, QRectF(x - 24, y - 9, 48, 18), "#ecd9b0", DEEP, 2, 8)
    for i, band in enumerate((RED, RED, "#7a4a1e")):
        p.fillRect(QRectF(x - 13 + i * 10, y - 8, 4, 16), QColor(band))


def _buzzer(p: QPainter, x: float, y: float, on: bool, t: float) -> None:
    _dot(p, _Q(x, y), 21, "#24304f", DEEP)
    _dot(p, _Q(x, y), 5, "#ffffff")
    if on:
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(3):
            r = 28 + (i * 12 + t * 120) % 36
            color = QColor(SKY)
            color.setAlphaF(max(0.0, 1 - (r - 28) / 36))
            p.setPen(QPen(color, 3))
            for side in (-50, 130):
                p.drawArc(QRectF(x - r, y - r, 2 * r, 2 * r), side * 16, 100 * 16)


def _battery(p: QPainter, x: float, y: float) -> None:
    _shape(p, QRectF(x - 52, y - 24, 104, 48), "#e8eefc", DEEP, 2, 7)
    for i, up in ((0, 1), (1, -1)):
        box = QRectF(x - 44, y - 19 + i * 20, 84, 17)
        _shape(p, box, SKY, DEEP, 1.5, 3)
        p.fillRect(QRectF(box.left() + 1 if up < 0 else box.right() - 17, box.top() + 1, 16, 15), QColor(YELLOW))
    _text(p, "+", x - 66, y - 34, 22, RED)
    _text(p, "−", x + 66, y - 34, 22, INK)


def _push(p: QPainter, x: float, y: float, down: bool) -> None:
    _shape(p, QRectF(x - 24, y - 12, 48, 24), "#dfe5f2", DEEP, 2, 5)
    _dot(p, _Q(x, y - (0 if down else 4)), 9, GREEN if down else "#8b98b8", DEEP)
    if down:
        _pointer(p, x + 2, y + 2)


def _pointer(p: QPainter, x: float, y: float) -> None:
    shape = QPolygonF([_Q(x + a, y + b) for a, b in ((0, 0), (0, 18), (5, 14), (8, 21), (11, 19), (8, 13), (14, 12))])
    _shape(p, shape, INK, "#ffffff", 1.5)


def _flow(p: QPainter, points: Sequence[tuple[float, float]], t: float) -> None:
    """Charge going round, so that a closed way can be told from an open one."""
    ends = [_Q(*point) for point in points]
    lengths = [math.hypot((b - a).x(), (b - a).y()) for a, b in zip(ends, ends[1:], strict=False)]
    whole = sum(lengths)
    for i in range(int(whole // 46)):
        at = (i * 46 + t * 4 * 46) % whole
        for a, b, length in zip(ends, ends[1:], lengths, strict=False):
            if at <= length:
                _dot(p, a + (b - a) * (at / length), 4, YELLOW)
                break
            at -= length


#: battery, up on the left, over the top and down on the right
_LOOP = ((190, 190), (90, 190), (90, 60), (410, 60), (410, 190), (310, 190))


def _circuit(p: QPainter, t: float, load: str = "led", button: bool = False, gap: str = "") -> None:
    down = not button or 0.35 < t < 0.85
    on = down and gap in ("", "metal")
    _wire(p, _LOOP)
    if on:
        _flow(p, _LOOP, t)
    _battery(p, 250, 190)
    if load == "led":  # the bell needs the whole battery
        _resistor(p, 170, 60)
    p.fillRect(QRectF(296, 50, 36, 20), QColor("white"))
    if load == "led":
        _wire(p, [(290, 60), (306, 60)])
        _wire(p, [(322, 60), (340, 60)])
        p.save()
        p.translate(314, 58)
        _led(p, 0, 0, on, legs=False)
        p.restore()
    else:
        _buzzer(p, 314, 60, on, t)
    if button:
        p.fillRect(QRectF(402, 104, 16, 44), QColor("white"))
        _push(p, 410, 126, down)
    if gap:
        p.fillRect(QRectF(80, 96, 20, 62), QColor("white"))
        if gap == "open":
            p.setPen(QPen(QColor(RED), 4, Qt.PenStyle.DotLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(_Q(90, 102), _Q(90, 152))
            _text(p, "؟", 60, 127, 30, RED)
        for y in (94, 160):
            _dot(p, _Q(90, y), 6, "#ffffff", BLUE, 3)


def _lamp(p: QPainter, t: float) -> None:
    _circuit(p, t)


def _conduct(p: QPainter, t: float, only: str = "") -> None:
    things = (("spoon", True), ("wood", False), ("foil", True), ("rubber", False))
    name, metal = next(((n, m) for n, m in things if n == only), things[int(t * 4) % 4])
    if only == "key":
        name, metal = "key", True
    _circuit(p, t, gap="metal" if metal else "other")
    p.save()
    p.translate(90, 127)
    if name == "spoon":
        _wire(p, [(0, 34), (0, -8)], "#9aa7c4", 6)
        p.setBrush(QColor("#c3cce0"))
        p.setPen(_pen("#7f8cab", 2))
        p.drawEllipse(_Q(0, -22), 10, 15)
    elif name == "key":
        _wire(p, [(0, 34), (0, -8)], "#d6a21e", 6)
        _wire(p, [(0, 30), (10, 30)], "#d6a21e", 5)
        _wire(p, [(0, 18), (8, 18)], "#d6a21e", 5)
        _dot(p, _Q(0, -20), 12, "#ffffff", "#d6a21e", 6)
    elif name == "wood":
        _shape(p, QRectF(-6, -36, 12, 72), "#d9a566", "#9a6a33", 2, 3)
    elif name == "foil":
        _shape(p, QRectF(-13, -36, 26, 72), "#d5dbe8", "#8b98b8", 2, 2)
        _wire(p, [(-8, -20), (6, -8), (-6, 8), (8, 22)], "#aab4cb", 2)
    else:
        _shape(p, QRectF(-14, -36, 28, 72), "#ff9fb0", "#c55a70", 2, 6)
        p.fillRect(QRectF(-13, 4, 26, 30), QColor(SKY))
    p.restore()
    words = {"spoon": "معدن", "wood": "خشب", "foil": "ألمنيوم", "rubber": "ممحاة", "key": "معدن"}[name]
    _text(p, words, 40, 127, 17, GREEN if metal else INK)


def _pair(p: QPainter, t: float, second: str = "led", missing: bool = False) -> None:
    out = second == "led" and not missing and t > 0.5
    left, right = ((190, 190), (80, 190), (80, 46), (420, 46), (420, 190), (310, 190)), ((80, 120), (420, 120))
    _wire(p, left)
    _flow(p, left, t)
    if missing:
        p.setPen(QPen(QColor(RED), 4, Qt.PenStyle.DotLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(_Q(80, 120), _Q(420, 120))
        _text(p, "؟", 250, 104, 30, RED)
    else:
        _wire(p, right)
        if not out:
            _flow(p, right, t)
        if second == "led":
            _resistor(p, 160, 120)
    _battery(p, 250, 192)
    _resistor(p, 160, 46)
    p.save()
    p.translate(320, 52)
    p.scale(0.85, 0.85)
    _led(p, 0, 0, True, legs=False)
    p.restore()
    if missing:
        return
    if second != "led":
        _buzzer(p, 320, 120, True, t)
        return
    if out:
        p.fillRect(QRectF(302, 108, 36, 20), QColor("white"))
    p.save()
    p.translate(320 + part(t, 0.5, 0.65) * 130, 126 - part(t, 0.5, 0.65) * 30)
    p.scale(0.85, 0.85)
    _led(p, 0, 0, not out, GREEN, legs=False)
    p.restore()


def _board(p: QPainter, x: float = 60, y: float = 110) -> None:
    """A controller board, seen from above; its pins are on the upper edge."""
    _shape(p, QRectF(x - 16, y + 18, 34, 34), "#c3cce0", DEEP, 2, 3)
    _shape(p, QRectF(x, y, 170, 96), "#1f6f9e", DEEP, 2, 8)
    _shape(p, QRectF(x + 40, y + 5, 122, 12), "#16224a", None, 0, 2)
    _shape(p, QRectF(x + 64, y + 79, 98, 12), "#16224a", None, 0, 2)
    for i in range(12):
        _dot(p, _Q(x + 46 + i * 10, y + 11), 2.2, "#c3cce0")
    for i in range(9):
        _dot(p, _Q(x + 70 + i * 10.5, y + 85), 2.2, "#c3cce0")
    _shape(p, QRectF(x + 74, y + 42, 80, 20), "#16224a", None, 0, 3)
    _dot(p, _Q(x + 36, y + 32), 4, "#7CFC98")


def _to(p: QPainter, i: int, x: float, y: float, color: str) -> None:
    """A wire from pin ``i`` to a part."""
    start = 106 + i * 10
    path = QPainterPath(_Q(start, 121))
    path.cubicTo(start, 121 - 80, x, y + 70, x, y)
    p.setPen(_pen(color, 3))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)


def _blink(p: QPainter, t: float) -> None:
    on = int(t * 4) % 2 == 0
    _board(p)
    _to(p, 9, 362, 140, RED)
    _wire(p, [(200, 195), (200, 208), (338, 208), (338, 136)], INK, 3)
    p.save()
    p.translate(276, 128)
    p.rotate(34)
    _resistor(p, 0, 0)
    p.restore()
    p.save()
    p.translate(350, 110)
    p.scale(1.5, 1.5)
    _led(p, 0, 0, on)
    p.restore()
    _text(p, "تشغيل" if on else "إطفاء", 430, 100, 20, RED if on else "#5b6a94")


def _traffic(p: QPainter, t: float) -> None:
    stage = 0 if t < 0.42 else 1 if t < 0.82 else 2
    _board(p)
    _shape(p, QRectF(338, 22, 66, 158), "#24304f", DEEP, 2, 14)
    _shape(p, QRectF(366, 180, 10, 36), "#24304f", None)
    for i, (color, lit) in enumerate(((RED, stage == 0), (YELLOW, stage == 2), (GREEN, stage == 1))):
        at = _Q(371, 52 + i * 49)
        _to(p, 5 + i * 2, 338, at.y(), color)
        if lit:
            _glow(p, at, 50, color)
        _dot(p, at, 18, QColor(color) if lit else QColor(color).darker(260))


def _doorbell(p: QPainter, t: float) -> None:
    down = 0.3 < t < 0.75
    _board(p)
    _to(p, 2, 290, 160, BLUE)
    _to(p, 9, 390, 122, RED)
    _push(p, 290, 160, down)
    p.save()
    p.translate(390, 104)
    p.scale(1.4, 1.4)
    _led(p, 0, 0, down)
    p.restore()


def _melody(p: QPainter, t: float) -> None:
    now = min(3, int(t * 4.6))
    _board(p)
    _to(p, 6, 300, 170, BLUE)
    _buzzer(p, 300, 170, t < 0.87, t)
    for i, name in enumerate(("دو", "ري", "مي", "فا")):
        if i <= now:
            x, y = 300 + i * 50, 100 - i * 19
            _wire(p, [(x + 9, y), (x + 9, y - 34), (x + 20, y - 26)], BLUE, 3)
            p.save()
            p.translate(x, y)
            p.rotate(-20)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(BLUE if i == now else SKY))
            p.drawEllipse(_Q(0, 0), 11, 8)
            p.restore()
            _text(p, name, x, y + 24, 16)


def _sos(p: QPainter, t: float) -> None:
    signs = "...---..."
    beats: list[tuple[float, float]] = []
    clock = 0.03
    for sign in signs:
        long = 0.11 if sign == "-" else 0.035
        beats.append((clock, clock + long))
        clock += long + 0.03
    on = any(a <= t < b for a, b in beats)
    p.save()
    p.translate(250, 118)
    p.scale(1.9, 1.9)
    _led(p, 0, 0, on)
    p.restore()
    x = 90.0
    for sign, (start, _end) in zip(signs, beats, strict=True):
        wide = 48 if sign == "-" else 14
        _shape(p, QRectF(x, 228, wide, 14), BLUE if t >= start else LINE, None, 0, 7)
        x += wide + 14 if x < 400 else 0
    _text(p, "SOS", 420, 60, 28)


def _night(p: QPainter, t: float) -> None:
    dark = part(t, 0.25, 0.4) - part(t, 0.8, 0.95)
    sky = QColor("#dcebff")
    deep = QColor("#16224a")
    mix = QColor.fromRgbF(*(a + (b - a) * dark for a, b in zip(sky.getRgbF()[:3], deep.getRgbF()[:3], strict=True)))
    _shape(p, QRectF(290, 24, 180, 150), mix, DEEP, 2, 12)
    p.save()
    p.setClipRect(QRectF(291, 25, 178, 148))
    _dot(p, _Q(350, 70 + dark * 130), 22, YELLOW)
    moon = QPainterPath()
    moon.addEllipse(_Q(420, 200 - dark * 135), 19, 19)
    bite = QPainterPath()
    bite.addEllipse(_Q(429, 194 - dark * 135), 17, 17)
    p.fillPath(moon.subtracted(bite), QColor("#fff3c4"))
    p.restore()
    _board(p, 60, 112)
    _to(p, 6, 250, 100, RED)
    p.save()
    p.translate(250, 82)
    p.scale(1.2, 1.2)
    _led(p, 0, 0, dark > 0.5, YELLOW)
    p.restore()
    _text(p, f"{round(780 - 600 * dark)}", 380, 196, 22)


def _gate(p: QPainter, t: float) -> None:
    up = part(t, 0.22, 0.36) - part(t, 0.78, 0.92)
    _board(p)
    _to(p, 2, 270, 172, BLUE)
    _push(p, 270, 172, 0.12 < t < 0.24)
    _shape(p, QRectF(322, 140, 34, 76), SKY, DEEP, 2, 5)
    p.save()
    p.translate(339, 156)
    p.rotate(-90 * up)
    _shape(p, QRectF(-8, -7, 140, 14), "#ffffff", DEEP, 2, 6)
    for i in range(4):
        p.fillRect(QRectF(18 + i * 30, -6, 14, 12), QColor(RED))
    _dot(p, _Q(0, 0), 9, "#24304f")
    p.restore()
    _text(p, f"{round(90 * up)}°", 430, 60, 24)


def _parking(p: QPainter, t: float) -> None:
    go = part(t, 0.05, 0.8)
    x = 60 + go * 206
    far = round(48 - go * 41)
    near = far < 10
    p.fillRect(QRectF(440, 90, 26, 126), QColor("#b9c4dc"))
    for y in range(4):
        _wire(p, [(440, 112 + y * 27), (466, 112 + y * 27)], "#8b98b8", 1.5)
    body = QPainterPath()
    body.addRoundedRect(QRectF(x, 166, 120, 34), 10, 10)
    body.addRoundedRect(QRectF(x + 24, 142, 62, 34), 12, 12)
    _shape(p, body.simplified(), SKY)
    _shape(p, QRectF(x + 32, 148, 46, 18), "#ffffff", DEEP, 1.5, 5)
    for wheel in (26, 94):
        _dot(p, _Q(x + wheel, 202), 14, "#24304f")
        _dot(p, _Q(x + wheel, 202), 5, "#ffffff")
    p.setBrush(Qt.BrushStyle.NoBrush)
    for i in range(3):
        r = 14 + (i * 22 + t * 200) % 66
        if x + 120 + r < 440:
            color = QColor(RED if near else BLUE)
            color.setAlphaF(1 - r / 90)
            p.setPen(QPen(color, 3))
            p.drawArc(QRectF(x + 120 - r, 178 - r, 2 * r, 2 * r), -30 * 16, 60 * 16)
    _text(p, f"\u2066{far} cm\u2069", 250, 50, 30, RED if near else BLUE)
    if near:
        _buzzer(p, 390, 50, True, t)


# ---------------------------------------------------------------- chemistry

def _glass(p: QPainter, x: float, wide: float, high: float, layers: Sequence[tuple[str | QColor, float]]) -> QRectF:
    """An open cup on the floor, filled from below; gives back the inside."""
    inside = QRectF(x - wide / 2, FLOOR - high, wide, high)
    form = QPainterPath(inside.topLeft())
    form.lineTo(inside.left(), inside.bottom() - 10)
    form.quadTo(inside.left(), inside.bottom(), inside.left() + 10, inside.bottom())
    form.lineTo(inside.right() - 10, inside.bottom())
    form.quadTo(inside.right(), inside.bottom(), inside.right(), inside.bottom() - 10)
    form.lineTo(inside.topRight())
    p.save()
    p.setClipPath(form, Qt.ClipOperation.IntersectClip)
    p.fillRect(inside, QColor(255, 255, 255, 200))
    y = inside.bottom()
    for color, share in layers:
        y -= high * share
        fill = QColor(color)
        fill.setAlphaF(0.85)
        p.fillRect(QRectF(inside.left(), y, wide, high * share + 0.5), fill)
    p.restore()
    p.setPen(_pen(DEEP, 3))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(form)
    return inside


def _mix(a: str, b: str, t: float) -> QColor:
    x, y = QColor(a).getRgbF(), QColor(b).getRgbF()
    return QColor.fromRgbF(*(m + (n - m) * min(1.0, max(0.0, t)) for m, n in zip(x[:3], y[:3], strict=True)))


def _bubbles(p: QPainter, box: QRectF, t: float, count: int, speed: float = 1, seed: int = 3) -> None:
    dice = random.Random(seed)
    for _ in range(count):
        x, start, r = dice.random(), dice.random(), dice.uniform(2, 5)
        y = (start + t * speed * 2) % 1
        _dot(p, _Q(box.left() + 10 + x * (box.width() - 20), box.bottom() - 6 - y * (box.height() - 8)), r, "#ffffff", SKY, 1.2)


def _dissolve(p: QPainter, t: float) -> None:
    fall, gone = part(t, 0.05, 0.3), part(t, 0.4, 0.8)
    for x, color, name, melts in ((150, "#ffffff", "سكر", True), (350, "#d9a566", "رمل", False)):
        box = _glass(p, x, 120, 140, (("#bfe0ff", 0.75),))
        dice = random.Random(5)
        for _ in range(34):
            a, b = dice.uniform(-46, 46), dice.uniform(0, 12)
            end = box.bottom() - 6 - b
            y = 30 + (end - 30) * min(1.0, fall * (0.8 + dice.random() * 0.4))
            grain = QColor(color)
            grain.setAlphaF(1 - gone if melts else 1)
            p.setPen(QPen(QColor(27, 60, 157, round(150 * (1 - gone if melts else 1))), 1))
            p.setBrush(grain)
            p.drawRect(QRectF(x + a * (0.3 + 0.7 * fall), y, 5, 5))
        turn = math.sin(t * 40) * 24 if 0.35 < t < 0.85 else 24
        _wire(p, [(x + turn, 186), (x + 34 + turn * 0.4, 40)], "#9aa7c4", 5)
        _text(p, name, x, 244, 19)


def _tower(p: QPainter, t: float) -> None:
    shares = [0.24 * part(t, start, start + 0.2) for start in (0.04, 0.3, 0.56)]
    colors = ("#d9962b", SKY, "#ffe08a")
    _glass(p, 250, 120, 176, tuple(zip(colors, shares, strict=True)))
    for i, (name, start) in enumerate((("عسل", 0.04), ("ماء", 0.3), ("زيت", 0.56))):
        if start < t < start + 0.2:
            _wire(p, [(250, 6), (250, FLOOR - 176 * sum(shares))], colors[i], 7)
        if t > start + 0.18:
            _text(p, name, 370, FLOOR - 21 - i * 42, 20)


def _colors(p: QPainter, t: float, first: str = "#3b7bff", second: str = "#ffd52e", both: str = "#38a83e") -> None:
    mixed = part(t, 0.35, 0.75)
    _glass(p, 100, 84, 96, ((first, 0.7),))
    _glass(p, 400, 84, 96, ((second, 0.7),))
    fill = 0.7 * part(t, 0.12, 0.4)
    _glass(p, 250, 110, 130, ((_mix(first, both, mixed), fill),))
    if 0.1 < t < 0.4:
        for x, color in ((236, first), (264, second)):
            for i in range(3):
                y = 10 + (i * 40 + t * 900) % 110
                _dot(p, _Q(x, y), 6, color)
    _text(p, "+", 175, 170, 32)
    _text(p, "+", 325, 170, 32)


def _egg(p: QPainter, t: float) -> None:
    up = part(t, 0.35, 0.75)
    for x, name, rise in ((140, "ماء", 0.0), (360, "ماء وملح", up)):
        box = _glass(p, x, 130, 150, (("#bfe0ff", 0.8),))
        if rise or x > 200:
            dice = random.Random(2)
            for _ in range(18):
                y = 20 + ((dice.random() + t * 2) % 1) * 90
                if t < 0.4:
                    p.fillRect(QRectF(x - 20 + dice.random() * 40, y, 4, 4), QColor("#9db3e0"))
        p.setPen(_pen("#b98a5a", 2))
        p.setBrush(QColor("#f6e2c8"))
        p.drawEllipse(_Q(x, box.bottom() - 28 - rise * 82 + 2 * math.sin(t * 12) * rise), 27, 21)
        _text(p, name, x, 244, 19)


def _cabbage(p: QPainter, t: float) -> None:
    turn = part(t, 0.3, 0.6)
    for x, end, name in ((95, "#ff5f8f", "خل"), (250, "#7a4fc9", "ماء"), (405, "#2f9fae", "بيكربونات")):
        _glass(p, x, 100, 126, ((_mix("#7a4fc9", end, turn), 0.72),))
        if 0.1 < t < 0.35 and x != 250:
            for i in range(3):
                _dot(p, _Q(x, 20 + (i * 30 + t * 800) % 90), 5, "#c9d2e6", DEEP, 1)
        _text(p, name, x, 244, 19)


def _volcano(p: QPainter, t: float) -> None:
    boil = part(t, 0.25, 0.45) - part(t, 0.85, 1.0)
    hill = QPainterPath(_Q(110, FLOOR))
    hill.cubicTo(180, 200, 200, 110, 222, 92)
    hill.lineTo(278, 92)
    hill.cubicTo(300, 110, 320, 200, 390, FLOOR)
    hill.closeSubpath()
    _shape(p, hill, "#8a6a55", DEEP, 2)
    if t < 0.25:
        _shape(p, QRectF(284, 20, 50, 30), "#ffffff", DEEP, 2, 6)
        _wire(p, [(286, 46), (252, 88)], "#c9d2e6", 6)
    dice = random.Random(9)
    for _ in range(70):
        a, b, r = dice.uniform(-1, 1), dice.random(), dice.uniform(6, 13)
        if boil <= 0:
            break
        run = (b + t * 1.3) % 1
        down = run * boil
        x = 250 + a * (26 + down * 92)
        y = 88 - 26 * boil * math.sin(run * math.pi) + down * 116 * abs(a)
        _dot(p, _Q(x, min(y, FLOOR - 4)), r * (0.5 + 0.5 * boil), "#ffb3bd" if dice.random() < 0.5 else "#ffffff", "#f07c8c", 1.2)
    if boil > 0.4:
        for i, x in enumerate((205, 250, 298)):
            _text(p, "CO₂", x, 44 - 14 * math.sin(t * 9 + i * 2), 17, "#5b6a94")


def _separate(p: QPainter, t: float) -> None:
    stage, now = min(2, int(t * 3)), t * 3 % 1
    if stage == 0:
        lift = part(now, 0.35, 0.8)
        _wire(p, [(170, FLOOR - 3), (330, FLOOR - 3)], DEEP, 4)
        heap = QPainterPath(_Q(180, FLOOR - 5))
        heap.quadTo(250, 150, 320, FLOOR - 5)
        p.fillPath(heap, QColor("#d9a566"))
        y = 160 - 60 * lift - 60 * (1 - part(now, 0, 0.35))
        _shape(p, QRectF(222, y - 40, 56, 26), RED, DEEP, 2, 4)
        p.fillRect(QRectF(223, y - 22, 54, 10), QColor("#c3cce0"))
        for i in range(4):
            at = y - 4 if now > 0.35 else 184
            _shape(p, QRectF(226 + i * 14, at, 8, 18), None, "#5b6a94", 2, 4)
        _text(p, "مغناطيس", 250, 244, 19)
    elif stage == 1:
        cone = QPolygonF([_Q(190, 50), _Q(310, 50), _Q(256, 122), _Q(244, 122)])
        _shape(p, cone, "#eef3ff", DEEP, 2.5)
        _shape(p, QPolygonF([_Q(222, 92), _Q(278, 92), _Q(254, 118), _Q(246, 118)]), "#d9a566", None)
        _glass(p, 250, 110, 72, (("#bfe0ff", 0.15 + 0.55 * now),))
        for i in range(2):
            _dot(p, _Q(250, 128 + (i * 30 + now * 200) % 50), 4, SKY)
        _text(p, "ماء وترشيح", 250, 244, 19)
    else:
        _dot(p, _Q(400, 50), 24, YELLOW)
        for i in range(8):
            a = i * math.pi / 4 + now
            _wire(p, [(400 + 32 * math.cos(a), 50 + 32 * math.sin(a)), (400 + 42 * math.cos(a), 50 + 42 * math.sin(a))], YELLOW, 4)
        _shape(p, QRectF(160, 196, 180, 18), "#bfe0ff" if now < 0.6 else "#ffffff", DEEP, 2.5, 8)
        for i in range(3):
            y = 180 - (now * 120 + i * 40) % 110
            wave = QPainterPath(_Q(200 + i * 46, y))
            wave.cubicTo(212 + i * 46, y - 8, 188 + i * 46, y - 18, 200 + i * 46, y - 26)
            p.setPen(_pen(SKY, 3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(wave)
        if now > 0.45:
            for i in range(11):
                _shape(p, QRectF(178 + i * 13, 199 + i % 3 * 3, 6, 6), "#ffffff", BLUE, 1)
        _text(p, "تبخير", 250, 244, 19)


def _crystal(p: QPainter, t: float) -> None:
    grow = part(t, 0.1, 0.9)
    _wire(p, [(160, FLOOR - 156), (340, FLOOR - 156)], "#e0a800", 8)
    _glass(p, 250, 150, 150, (("#cfe6ff", 0.8),))
    _wire(p, [(250, 60), (250, 186)], "#8b98b8", 3)
    dice = random.Random(4)
    for i in range(15):
        size = grow * dice.uniform(9, 24)
        at = _Q(250 + dice.uniform(-13, 13), 104 + i * 5.6)
        p.save()
        p.translate(at)
        p.rotate(dice.uniform(0, 90))
        _shape(p, QRectF(-size / 2, -size / 2, size, size), "#ffffff", BLUE, 1.6)
        p.restore()
    _text(p, f"اليوم {1 + int(t * 7)}", 420, 60, 22)


def _atoms(p: QPainter, t: float) -> None:
    join = part(t, 0.1, 0.4)
    for x, y, inner, outer, spread, name in ((130, 104, RED, "#ffffff", 104.5, "H₂O"), (360, 116, "#3b4668", RED, 180, "CO₂")):
        r = 62 + (1 - join) * 46
        half = math.radians(spread / 2)
        spots = [_Q(x + side * r * math.sin(half), y + r * math.cos(half)) for side in (-1, 1)]
        for at in spots:
            if join > 0.95:
                if name == "CO₂":
                    for lift in (-5, 5):
                        _wire(p, [(x, y + lift), (at.x(), at.y() + lift)], "#8b98b8", 5)
                else:
                    _wire(p, [(x, y), (at.x(), at.y())], "#8b98b8", 7)
        for at in spots:
            _dot(p, at, 21 if name == "H₂O" else 28, outer, DEEP)
            _text(p, "H" if name == "H₂O" else "O", at.x(), at.y(), 19, INK if name == "H₂O" else "#ffffff")
        _dot(p, _Q(x, y), 31, inner, DEEP)
        _text(p, "O" if name == "H₂O" else "C", x, y, 22, "#ffffff")
        _text(p, name, x, 242, 24)


def _balance(p: QPainter, t: float) -> None:
    """Hydrogen and oxygen; the numbers in front are put in one after the other."""
    stage = 0 if t < 0.33 else 1 if t < 0.62 else 2
    tilt = {0: 0.0, 1: -9.0, 2: 0.0}[stage]
    left, right = {0: ("H₂ + O₂", "H₂O"), 1: ("H₂ + O₂", "2 H₂O"), 2: ("2 H₂ + O₂", "2 H₂O")}[stage]
    if stage == 0:
        tilt = 9.0
    _shape(p, QPolygonF([_Q(250, 104), _Q(222, FLOOR), _Q(278, FLOOR)]), BLUE, None)
    p.save()
    p.translate(250, 104)
    p.rotate(-tilt)
    _shape(p, QRectF(-190, -6, 380, 12), SKY, DEEP, 2, 6)
    for x, words in ((-125, left), (125, right)):
        _shape(p, QRectF(x - 68, -54, 136, 46), "#ffffff", DEEP, 2, 10)
        _text(p, words, x, -31, 21)
    p.restore()
    _dot(p, _Q(250, 104), 9, YELLOW, DEEP)
    _text(p, "متوازنة" if stage == 2 else "غير متوازنة", 250, 244, 20, GREEN if stage == 2 else RED)


def _speed(p: QPainter, t: float) -> None:
    for x, name, color, quick in ((95, "بارد", "#a8d2ff", 0.4), (250, "عادي", "#d3e4ff", 0.75), (405, "دافئ", "#ffd9cc", 1.5)):
        box = _glass(p, x, 106, 134, ((color, 0.75),))
        left = max(0.0, 1 - t * quick)
        water = QRectF(box.left(), box.top() + 34, box.width(), box.height() - 34)
        if left:
            _bubbles(p, water, t, round(26 * quick), quick, round(x))
            _shape(p, QRectF(x - 20 * left, box.bottom() - 14, 40 * left, 11), "#ff9f43", DEEP, 1.5, 4)
        _text(p, name, x, 244, 19)


def _neutral(p: QPainter, t: float) -> None:
    drops = int(min(1.0, t / 0.8) * 19)
    near = part(drops / 19, 0.7, 1.0)
    _glass(p, 250, 140, 120, ((_mix("#ff5f8f", "#7a4fc9", near), 0.55 + drops * 0.006),))
    _shape(p, QRectF(238, 8, 24, 44), "#cfe6ff", DEEP, 2, 6)
    _shape(p, QPolygonF([_Q(243, 52), _Q(257, 52), _Q(250, 66)]), "#cfe6ff", DEEP, 2)
    if t < 0.8:
        _dot(p, _Q(250, 70 + (t * 19 / 0.8 % 1) * 66), 5, SKY)
    _text(p, f"{drops} قطرة", 400, 60, 22)
    if t > 0.82:
        _text(p, "تعادل", 250, 244, 20, GREEN)


# ---------------------------------------------------------------- solids and printing

def _face(p: QPainter, points: Sequence[QPointF], color: str, shade: int) -> None:
    _shape(p, QPolygonF(list(points)), QColor(color).lighter(shade) if shade > 100 else QColor(color).darker(200 - shade), DEEP, 1.8)


def _box(p: QPainter, x: float, y: float, w: float, h: float, d: float, color: str = SKY) -> None:
    """A block standing on ``y`` with its front corner at ``x``, seen from the corner."""
    a, b = _Q(-w * 0.87, -w * 0.4), _Q(d * 0.87, -d * 0.4)
    o, up = _Q(x, y), _Q(0, -h)
    _face(p, (o, o + a, o + a + up, o + up), color, 100)
    _face(p, (o, o + b, o + b + up, o + up), color, 75)
    _face(p, (o + up, o + a + up, o + a + b + up, o + b + up), color, 130)


def _drum(p: QPainter, x: float, y: float, r: float, h: float, color: str = SKY, hole: float = 0) -> None:
    flat = r * 0.42
    side = QPainterPath(_Q(x - r, y - h))
    side.lineTo(x - r, y)
    side.arcTo(QRectF(x - r, y - flat, 2 * r, 2 * flat), 180, 180)
    side.lineTo(x + r, y - h)
    side.closeSubpath()
    light = QLinearGradient(x - r, 0, x + r, 0)
    light.setColorAt(0, QColor(color).lighter(112))
    light.setColorAt(1, QColor(color).darker(128))
    p.setPen(_pen(DEEP, 1.8))
    p.setBrush(light)
    p.drawPath(side)
    p.setBrush(QColor(color).lighter(130))
    p.drawEllipse(_Q(x, y - h), r, flat)
    if hole:
        p.setBrush(QColor(DEEP))
        p.drawEllipse(_Q(x, y - h), hole, hole * 0.42)


def _cone(p: QPainter, x: float, y: float, r: float, h: float, color: str = RED) -> None:
    form = QPainterPath(_Q(x, y - h))
    form.lineTo(x - r, y)
    form.arcTo(QRectF(x - r, y - r * 0.42, 2 * r, r * 0.84), 180, 180)
    form.closeSubpath()
    light = QLinearGradient(x - r, 0, x + r, 0)
    light.setColorAt(0, QColor(color).lighter(115))
    light.setColorAt(1, QColor(color).darker(125))
    p.setPen(_pen(DEEP, 1.8))
    p.setBrush(light)
    p.drawPath(form)


def _ball(p: QPainter, x: float, y: float, r: float, color: str = YELLOW) -> None:
    light = QRadialGradient(_Q(x - r * 0.35, y - r * 0.4), r * 1.4)
    light.setColorAt(0, QColor(color).lighter(140))
    light.setColorAt(1, QColor(color).darker(118))
    p.setPen(_pen(DEEP, 1.8))
    p.setBrush(light)
    p.drawEllipse(_Q(x, y), r, r)


def _roof(p: QPainter, x: float, y: float, w: float, h: float, color: str = RED) -> None:
    a, b = _Q(-w * 0.87, -w * 0.4), _Q(w * 0.87, -w * 0.4)
    o = _Q(x, y)
    top = _Q(x, y - w * 0.4 - h)
    _face(p, (o, o + a, top), color, 100)
    _face(p, (o, o + b, top), color, 75)


def _nozzle(p: QPainter, x: float, y: float) -> None:
    _shape(p, QRectF(x - 20, y - 52, 40, 30), "#5b6a94", DEEP, 2, 4)
    _shape(p, QPolygonF([_Q(x - 12, y - 22), _Q(x + 12, y - 22), _Q(x + 3, y), _Q(x - 3, y)]), YELLOW, DEEP, 2)


def _solids(p: QPainter, t: float) -> None:
    roll = 26 * math.sin(t * 2 * math.pi)
    _ball(p, 95 + roll, 174, 40)
    _box(p, 250, 212, 66, 68, 66)
    _drum(p, 405, 198, 42, 86, GREEN)
    for x, name in ((95, "كرة"), (250, "مكعب"), (405, "أسطوانة")):
        _text(p, name, x, 246, 19)


def _party(p: QPainter, _t: float) -> None:
    _cone(p, 250, 196, 62, 140)
    _ball(p, 250, 52, 13)
    _text(p, "مخروط", 250, 246, 19)


def _house(p: QPainter, t: float) -> None:
    _box(p, 250, 212, 92, 82, 92)
    _shape(p, QPolygonF([_Q(276, 200), _Q(298, 190), _Q(298, 144), _Q(276, 154)]), "#ffffff", DEEP, 1.8)
    _roof(p, 250, 130 - 38 * (1 - part(t, 0.15, 0.5)), 100, 50)


def _rocket(p: QPainter, t: float) -> None:
    lift = 24 * part(t, 0.5, 0.9)
    if t > 0.5:
        _cone_flame(p, 250, 196 - lift, t)
    _drum(p, 250, 190 - lift, 36, 90)
    _cone(p, 250, 100 - lift, 36, 62)


def _cone_flame(p: QPainter, x: float, y: float, t: float) -> None:
    tail = 26 + 8 * math.sin(t * 60)
    _shape(p, QPolygonF([_Q(x - 18, y + 6), _Q(x + 18, y + 6), _Q(x, y + 10 + tail)]), YELLOW, RED, 2)


def _hole(p: QPainter, t: float) -> None:
    out, through = part(t, 0.55, 0.85), part(t, 0.1, 0.4)
    _box(p, 250, 212, 104, 100, 104)
    at = _Q(250 - 104 * 0.435, 212 - 104 * 0.2 - 50)
    p.save()
    p.translate(at)
    p.shear(0, 0.46)
    p.setPen(_pen(DEEP, 2))
    p.setBrush(QColor(DEEP if out > 0 else "#9fc4ff"))
    p.drawEllipse(_Q(0, 0), 21, 25)
    if out:
        p.setClipRect(QRectF(-40, -40, 80, 80))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(_Q(7, 3), 11, 15)
    p.restore()
    slide = (1 - through) * 120 + out * 150
    if out < 1 and slide > 0:
        p.save()
        p.setOpacity(1 - out * 0.9)
        p.translate(at.x() - slide * 0.87, at.y() - slide * 0.4)
        p.rotate(24.7)
        _shape(p, QRectF(-46, -23, 46, 46), "#ffc9cf", RED, 2, 14)
        p.restore()


def _ring(p: QPainter, _t: float) -> None:
    _drum(p, 250, 186, 78, 30, YELLOW, hole=52)


def _layers(p: QPainter, t: float) -> None:
    done = min(8, int(t * 9.4))
    _shape(p, QRectF(130, 200, 240, 14), "#24304f", DEEP, 2, 4)
    _drum_layers = [_mix(SKY, BLUE, i / 11) for i in range(8)]
    for i in range(done):
        _drum(p, 250, 188 - i * 14, 56, 12, _drum_layers[i].name())
    if done < 8:
        x = 250 + 52 * math.sin(t * 60)
        _wire(p, [(60, 134 - done * 14), (440, 134 - done * 14)], "#8b98b8", 5)
        _nozzle(p, x, 178 - done * 14)
    _text(p, f"طبقة {done}", 430, 246, 19)


def _plate(p: QPainter, t: float, words: str, hole: bool = True) -> None:
    turn = 1.0 if not hole else part(t, 0.55, 0.75)
    for deep in range(7, -1, -1):
        _shape(p, QRectF(100, 80 + deep, 300, 100), BLUE if deep else SKY, DEEP if deep in (0, 7) else None, 2, 26)
    if part(t, 0.1, 0.35) or not hole:
        font = QFont(p.font())
        font.setPixelSize(50)
        font.setWeight(QFont.Weight.Black)
        p.setFont(font)
        rise = 5 * (part(t, 0.1, 0.35) if hole else 1)
        for lift in range(round(rise) + 1):
            p.setPen(QColor("#ffffff" if lift == round(rise) else DEEP))
            p.drawText(QRectF(110, 80 - lift, 240, 100), Qt.AlignmentFlag.AlignCenter, words)
    if hole:
        at = _Q(362, 130)
        if turn > 0:
            _dot(p, at, 13 * turn, "#ffffff", DEEP, 2)
        if t > 0.8:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(_pen("#9aa7c4", 5))
            p.drawEllipse(_Q(394, 130), 33, 33)


def _tag(p: QPainter, t: float) -> None:
    _plate(p, t, "اسمي")


def _pens(p: QPainter, t: float) -> None:
    for i, (x, color) in enumerate(((226, RED), (252, GREEN), (276, YELLOW))):
        down = part(t, 0.35 + i * 0.14, 0.5 + i * 0.14)
        if down > 0:
            y = -110 + down * 142
            _shape(p, QRectF(x - 6, y, 12, 100), color, DEEP, 1.8, 2)
            _shape(p, QPolygonF([_Q(x - 6, y), _Q(x + 6, y), _Q(x, y - 15)]), "#f6e2c8", DEEP, 1.8)
    # the front half hides the feet of the pens
    p.setPen(_pen(DEEP, 1.8))
    r, y, h = 58, 194, 92
    front = QPainterPath(_Q(250 - r, y - h))
    front.lineTo(250 - r, y)
    front.arcTo(QRectF(250 - r, y - 24, 2 * r, 48), 180, 180)
    front.lineTo(250 + r, y - h)
    front.arcTo(QRectF(250 - r, y - h - 24, 2 * r, 48), 0, -180)
    front.closeSubpath()
    light = QLinearGradient(250 - r, 0, 250 + r, 0)
    light.setColorAt(0, QColor(SKY).lighter(112))
    light.setColorAt(1, QColor(SKY).darker(128))
    p.setBrush(light)
    p.drawPath(front)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(250 - r, y - h - 24, 2 * r, 48), 0, 180 * 16)
    p.setPen(_pen(DEEP, 1.8))
    p.drawArc(QRectF(250 - r + 7, y - h - 20, 2 * r - 14, 40), 0, 180 * 16)


def _dish(p: QPainter, _t: float) -> None:
    form = QPolygonF([_Q(130, 110), _Q(130, 190), _Q(370, 190), _Q(370, 110), _Q(352, 110), _Q(352, 172), _Q(148, 172), _Q(148, 110)])
    _shape(p, form, SKY)
    _text(p, "\u20662 mm\u2069", 96, 146, 18)
    _text(p, "\u20662 mm\u2069", 250, 204, 18, DEEP)
    _text(p, "مقطع من الجانب", 250, 246, 18)


def _measure(p: QPainter, t: float) -> None:
    wide = 180 * part(t, 0.1, 0.55)
    _shape(p, QRectF(140, 84, 180, 70), "#ff9fb0", "#c55a70", 2, 10)
    p.fillRect(QRectF(230, 85, 89, 68), QColor(SKY))
    _shape(p, QRectF(110, 166, 280, 44), "#fff0c2", DEEP, 2, 4)
    for i in range(41):
        x = 140 + i * 6
        _wire(p, [(x, 167), (x, 186 if i % 10 == 0 else 180 if i % 5 == 0 else 175)], DEEP, 1.4)
        if i % 10 == 0:
            _text(p, str(i // 10), x, 196, 14, DEEP)
    _wire(p, [(140, 66), (140 + wide, 66)], RED, 3)
    for x in (140, 140 + wide):
        _wire(p, [(x, 58), (x, 74)], RED, 3)
    if t > 0.55:
        _text(p, "\u20663 cm = 30 mm\u2069", 240, 34, 24)


def _orient(p: QPainter, t: float) -> None:
    turn = part(t, 0.4, 0.62)
    _shape(p, QRectF(100, 200, 300, 14), "#24304f", DEEP, 2, 4)
    if turn < 0.02:
        for x in (176, 192, 208, 292, 308, 324):
            _wire(p, [(x, 198), (x, 112)], "#ff9f43", 3)
    p.save()
    p.translate(250, 138)
    p.rotate(180 * turn)
    form = QPolygonF([_Q(-86, -62), _Q(86, -62), _Q(86, -26), _Q(20, -26), _Q(20, 62), _Q(-20, 62), _Q(-20, -26), _Q(-86, -26)])
    _shape(p, form, SKY)
    p.restore()
    _text(p, "يحتاج دعامات" if turn < 0.5 else "بلا دعامات", 250, 246, 20, RED if turn < 0.5 else GREEN)


def _fit(p: QPainter, t: float) -> None:
    down = part(t, 0.2, 0.6)
    _shape(p, QPolygonF([_Q(140, 110), _Q(140, 208), _Q(360, 208), _Q(360, 110), _Q(340, 110), _Q(340, 190), _Q(160, 190), _Q(160, 110)]), SKY)
    y = 22 + down * 70
    _shape(p, QPolygonF([_Q(136, y), _Q(364, y), _Q(364, y + 17), _Q(332, y + 17), _Q(332, y + 48), _Q(168, y + 48), _Q(168, y + 17), _Q(136, y + 17)]), YELLOW)
    if t > 0.62:
        for x in (164, 336):
            _wire(p, [(x, 112), (x, 138)], RED, 3)
        _text(p, "فراغ صغير", 250, 160, 19, RED)


def _slices(p: QPainter, t: float) -> None:
    fine = t >= 0.5
    now = t * 2 % 1
    count = 16 if fine else 8
    step = 128 / count
    _shape(p, QRectF(130, 200, 240, 14), "#24304f", DEEP, 2, 4)
    for i in range(int(min(1.0, now * 1.25) * count)):
        middle = (i + 0.5) * step
        half = 74 * math.sqrt(max(0.0, 1 - (middle / 132) ** 2))
        _shape(p, QRectF(250 - half, 200 - (i + 1) * step, 2 * half, step - 0.6), _mix(SKY, BLUE, i / count / 1.4), None, 0, min(4, step / 2))
    _text(p, "طبقات رقيقة: أنعم وأبطأ" if fine else "طبقات سميكة: أسرع وأخشن", 250, 246, 19)


def _overhang(p: QPainter, t: float) -> None:
    stage = min(2, int(t * 3))
    lean = (30, 45, 75)[stage]
    good = lean <= 45
    _shape(p, QRectF(100, 200, 300, 14), "#24304f", DEEP, 2, 4)
    _shape(p, QRectF(190, 70, 34, 130), SKY)
    far = _Q(224 + 120 * math.sin(math.radians(lean)), 178 - 120 * math.cos(math.radians(lean)))
    _wire(p, [(224, 178), (far.x(), far.y())], DEEP, 25)
    _wire(p, [(224, 178), (far.x(), far.y())], SKY if good else "#ff9fa3", 21)
    p.setPen(QPen(QColor(BLUE), 2, Qt.PenStyle.DashLine))
    p.drawLine(_Q(236, 178), _Q(236, 50))
    if not good:
        for i in range(4):
            _wire(p, [(272 + i * 20, 176), (272 + i * 20, 184 + 9 * math.sin(t * 30 + i))], RED, 2.5)
    _text(p, f"{lean}°", 420, 80, 30, GREEN if good else RED)
    _text(p, "يُطبع غالباً" if good else "يتدلى", 250, 246, 20, GREEN if good else RED)


def _shelf(p: QPainter, _t: float) -> None:
    _shape(p, QPolygonF([_Q(180, 60), _Q(214, 60), _Q(214, 80), _Q(330, 80), _Q(330, 96), _Q(214, 200), _Q(180, 200)]), SKY)
    _text(p, "45°", 306, 160, 26, GREEN)


def _scad(p: QPainter, t: float) -> None:
    wide = 60 + 50 * (0.5 - 0.5 * math.cos(t * 2 * math.pi))
    _box(p, 330, 212, wide, 70, wide)
    top = _Q(330, 142)
    k = 0.80
    a, b = _Q(-wide * 0.87, -wide * 0.4), _Q(wide * 0.87, -wide * 0.4)
    middle = top + (a + b) / 2
    _shape(p, QPolygonF([middle + (corner - middle) * k for corner in (top, top + a, top + a + b, top + b)]), DEEP, DEEP, 1.5)
    _shape(p, QRectF(24, 90, 160, 50), DEEP, None, 0, 10)
    _text(p, f"\u2066size = {round(wide)};\u2069", 104, 115, 21, "#ffffff")


Scene = Callable[[QPainter, float], None]
SCENES: dict[str, Scene] = {
    "lamp": _lamp, "lamp_example": lambda p, t: _circuit(p, t, "buzzer"), "lamp_step": lambda p, t: _circuit(p, t, gap="open"),
    "button": lambda p, t: _circuit(p, t, button=True), "button_example": lambda p, t: _circuit(p, t, "buzzer", True),
    "button_step": lambda p, t: _circuit(p, t, gap="open"),
    "conduct": _conduct, "conduct_example": lambda p, t: _conduct(p, t, "key"),
    "pair": _pair, "pair_example": lambda p, t: _pair(p, t, "buzzer"), "pair_step": lambda p, t: _pair(p, t, missing=True),
    "blink": _blink, "traffic": _traffic, "doorbell": _doorbell, "melody": _melody,
    "sos": _sos, "night": _night, "gate": _gate, "parking": _parking,
    "dissolve": _dissolve, "tower": _tower, "colors": _colors, "egg": _egg,
    "colors_example": lambda p, t: _colors(p, t, "#ff4f4f", "#ffd52e", "#ff9326"),
    "cabbage": _cabbage, "volcano": _volcano, "separate": _separate, "crystal": _crystal,
    "atoms": _atoms, "balance": _balance, "speed": _speed, "neutral": _neutral,
    "solids": _solids, "solids_example": _party, "house": _house, "house_example": _rocket, "hole": _hole, "hole_example": _ring,
    "layers": _layers, "tag": _tag, "tag_example": lambda p, t: _plate(p, t, "12", hole=False), "pens": _pens, "pens_example": _dish,
    "measure": _measure, "orient": _orient, "fit": _fit, "slices": _slices, "overhang": _overhang, "overhang_example": _shelf,
    "scad": _scad,
}


def draw(p: QPainter, name: str, wide: float, high: float, t: float) -> None:
    """Fits the sheet into the space, with its floor at eight tenths of the height."""
    k = min(wide / WIDE, high / HIGH)
    p.save()
    p.translate((wide - WIDE * k) / 2, high * 0.8 - FLOOR * k)
    p.scale(k, k)
    SCENES[name](p, t)
    p.restore()

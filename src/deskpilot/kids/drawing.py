"""Things that are drawn: the blueprint, blocks as in the lesson, the little film of a result, and confetti."""

from __future__ import annotations

import math
import random
import re
import time
from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from deskpilot.kids.scenes import SCENES, draw

BLUE, DEEP, SKY, LINE = "#1a3b9d", "#12296f", "#dfe8fb", "#c5d3f3"
INK, SOFT, GOLD = "#16224a", "#5b6a94", "#ffc53d"
#: As in Scratch, so that a child finds the drawer by its colour.
BLOCK = {"event": "#e0a800", "motion": "#4c97ff", "looks": "#9966ff", "control": "#ef9b16", "sensing": "#3aa6cc",
         "operator": "#4caf50", "variable": "#f27f0c", "mine": "#ee5a78", "pin": "#0c8f9c"}


def grid(p: QPainter, area: QRectF, color: QColor, step: int = 24) -> None:
    """Drawing paper; every fifth line is stronger."""
    for axis in (0, 1):
        length = area.width() if axis == 0 else area.height()
        for i in range(int(length / step) + 1):
            shade = QColor(color)
            shade.setAlphaF(color.alphaF() * (1.0 if i % 5 == 0 else 0.45))
            p.setPen(QPen(shade, 1))
            if axis == 0:
                p.drawLine(QPointF(area.left() + i * step, area.top()), QPointF(area.left() + i * step, area.bottom()))
            else:
                p.drawLine(QPointF(area.left(), area.top() + i * step), QPointF(area.right(), area.top() + i * step))


def gear(center: QPointF, radius: float, teeth: int = 10, turn: float = 0.0) -> QPainterPath:
    points, step = QPolygonF(), 2 * math.pi / teeth
    for i in range(teeth):
        for part, far in ((-0.30, 0.84), (-0.19, 1.0), (0.19, 1.0), (0.30, 0.84)):
            angle = (i + part) * step + turn
            points.append(center + QPointF(math.cos(angle), math.sin(angle)) * radius * far)
    path = QPainterPath()
    path.addPolygon(points)
    path.closeSubpath()
    return path


def feather(p: QPainter, at: QPointF, size: float, turn: float = 35.0) -> None:
    p.save()
    p.translate(at)
    p.rotate(turn)
    p.scale(size / 20, size / 20)
    vane = QPainterPath(QPointF(0, 9))
    vane.cubicTo(-9, 4, -7, -8, 0, -11)
    vane.cubicTo(7, -8, 9, 4, 0, 9)
    p.fillPath(vane, QColor(GOLD))
    p.setPen(QPen(QColor("#b97f0a"), 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(0, -7), QPointF(0, 13))
    for y in (-2, 2.5):
        p.drawLine(QPointF(0, y + 2), QPointF(4, y - 1))
        p.drawLine(QPointF(0, y + 2), QPointF(-4, y - 1))
    p.restore()


# ---------------------------------------------------------------- blocks

class BlocksView(QWidget):
    """A few blocks, right to left as Scratch shows them in Arabic."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._blocks: Sequence[Any] = ()
        self._big = 1.0

    def show_blocks(self, blocks: Sequence[Any], big: float = 1.0) -> None:
        self._blocks, self._big = blocks, big
        self.setMinimumHeight(round(self._height(blocks) + 18 * big))
        words = [item[1] for item in blocks if isinstance(item, list)]
        self.setAccessibleName(". ".join(re.sub("[{}]", "", word) for word in words))
        self.update()

    def _font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(round(16 * self._big))
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def _height(self, blocks: Sequence[Any]) -> float:
        row, high = 40 * self._big, 0.0
        for block in blocks:
            high += row
            if len(block) > 2:
                high += self._height(block[2]) + 16 * self._big
            if len(block) > 4:
                high += row * 0.7 + self._height(block[4])
        return high

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(self._font())
        need = max((self._width(b) for b in self._blocks), default=1) + 20
        if need > self.width():  # rather small than cut off
            p.translate(self.width(), 0)
            p.scale(self.width() / need, self.width() / need)
            p.translate(-self.width(), 0)
        self._stack(p, self._blocks, self.width() - 6, 6)
        p.end()

    def _parts(self, words: str) -> list[tuple[str, bool]]:
        return [(part.strip("{}"), part.startswith("{")) for part in re.split(r"(\{[^}]*\})", words) if part.strip()]

    def _width(self, block: Sequence[Any]) -> float:
        metrics, wide = QFontMetricsF(self._font()), 26 * self._big
        for text, is_field in self._parts(block[1]):
            wide += 30 * self._big if text == "flag" else metrics.horizontalAdvance(text.strip()) + (24 if is_field else 8) * self._big
        inner = [self._width(b) + 18 * self._big for part in block[2::2] if isinstance(part, list) for b in part]
        return max([wide, 150 * self._big, *inner])

    def _stack(self, p: QPainter, blocks: Sequence[Any], right: float, y: float) -> float:
        for block in blocks:
            y = self._block(p, block, right, y)
        return y

    def _block(self, p: QPainter, block: Sequence[Any], right: float, y: float) -> float:
        k = self._big
        row, color, wide = 40 * k, QColor(BLOCK[block[0]]), self._width(block)
        inside = [part for part in block[2:] if isinstance(part, list)]
        if not inside:
            self._slab(p, right, y, wide, row, color, hat=block[0] in ("event", "mine"))
            self._words(p, block[1], right - 12 * k, y, row)
            return y + row
        top, said = y, []
        for i, part in enumerate(inside):
            head = row if i == 0 else row * 0.7
            self._slab(p, right, y, wide, head, color, notch=i == 0)
            said.append((block[1] if i == 0 else block[3], y, head))
            y = self._stack(p, part, right - 18 * k, y + head)
        self._slab(p, right, y, wide, 16 * k, color, notch=False)
        p.fillRect(QRectF(right - 18 * k, top + row - 4, 18 * k, y - top - row + 8), color)
        for words, at, head in said:
            self._words(p, words, right - 12 * k, at, head)
        return y + 16 * k

    def _slab(self, p: QPainter, right: float, y: float, wide: float, high: float, color: QColor, hat: bool = False,
              notch: bool = True) -> None:
        k, body = self._big, QPainterPath()
        body.addRoundedRect(QRectF(right - wide, y, wide, high - 1.5), 6 * k, 6 * k)
        if hat:
            crown = QPainterPath(QPointF(right, y + 8))
            crown.cubicTo(right - 20 * k, y - 9 * k, right - 70 * k, y - 9 * k, right - 96 * k, y + 3)
            crown.lineTo(right - 96 * k, y + 8)
            crown.closeSubpath()
            body = body.united(crown)
        plug = QPainterPath()
        plug.addRoundedRect(QRectF(right - 44 * k, y + high - 6, 22 * k, 8), 3, 3)
        p.setPen(Qt.PenStyle.NoPen)
        p.fillPath(body.united(plug), color)
        if notch and not hat:
            p.fillRect(QRectF(right - 43 * k, y - 0.5, 20 * k, 2.2), color.darker(118))

    def _words(self, p: QPainter, words: str, right: float, y: float, high: float) -> None:
        k, metrics, x = self._big, QFontMetricsF(p.font()), right
        for text, is_field in self._parts(words):
            text = text.strip()
            if text == "flag":
                flag = QPainterPath(QPointF(x - 20 * k, y + high * .27))
                flag.cubicTo(x - 13 * k, y + high * .18, x - 9 * k, y + high * .38, x - 2 * k, y + high * .27)
                flag.lineTo(x - 2 * k, y + high * .52)
                flag.cubicTo(x - 9 * k, y + high * .62, x - 13 * k, y + high * .42, x - 20 * k, y + high * .52)
                p.fillPath(flag, QColor("#2fae5c"))
                p.setPen(QPen(QColor("#1d7a3e"), 2 * k))
                p.drawLine(QPointF(x - 20 * k, y + high * .24), QPointF(x - 20 * k, y + high * .8))
                x -= 28 * k
                continue
            wide = metrics.horizontalAdvance(text)
            box = QRectF(x - wide - (18 * k if is_field else 0), y + 6 * k, wide + (18 * k if is_field else 0), high - 14 * k) if is_field else QRectF(x - wide, y, wide, high - 2 * k)
            if is_field:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("white"))
                p.drawRoundedRect(box, box.height() / 2, box.height() / 2)
            p.setPen(QColor(INK) if is_field else QColor("white"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
            x = box.left() - 6 * k


# ---------------------------------------------------------------- the little film

class Film(QWidget):
    """What the finished mission looks like, played again and again by a small robot."""

    SECONDS = 4.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(300, 190)
        self._scene, self._started, self.clock = "walk", time.monotonic(), time.monotonic
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self.update)

    def play(self, scene: str) -> None:
        self._scene, self._started = scene, self.clock()
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        clip = QPainterPath()
        clip.addRoundedRect(area, 18, 18)
        p.fillPath(clip, QColor("white"))
        p.save()
        p.setClipPath(clip)
        grid(p, area, QColor(LINE), 20)
        w, h, t = area.width(), area.height(), (self.clock() - self._started) % self.SECONDS / self.SECONDS
        ground = h * 0.80
        p.fillRect(QRectF(0, ground, w, h), QColor(SKY))
        p.setPen(QPen(QColor(BLUE), 2))
        p.drawLine(QPointF(0, ground), QPointF(w, ground))
        paint_scene(p, self._scene, w, h, t)
        p.restore()
        p.setPen(QPen(QColor(LINE), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(area, 18, 18)
        p.end()

    # Every scene gets the size, the ground and the time from 0 to 1.

    def _walk(self, p, w, h, ground, t) -> None:
        go = min(1.0, max(0.0, (t - 0.2) / 0.4))
        self._flag(p, w, t < 0.2)
        robot(p, w * (0.25 + 0.4 * _soft(go)), ground, stride=go * 5 if 0 < go < 1 else 0)

    def _parade(self, p, w, h, ground, t) -> None:
        steps = min(10, int(max(0.0, t - 0.12) * 13))
        self._flag(p, w, t < 0.12)
        for i in range(steps):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(LINE))
            p.drawEllipse(QPointF(w * (0.18 + 0.06 * i), ground + 9), 5, 3)
        robot(p, w * (0.18 + 0.06 * steps), ground, stride=steps)
        _words(p, f"{steps}", QPointF(w * 0.5, h * 0.2), 24)

    def _say(self, p, w, h, ground, t) -> None:
        self._flag(p, w, t < 0.18)
        robot(p, w * 0.42, ground, talk=0.2 < t < 0.75)
        if 0.2 < t < 0.75:
            _bubble(p, "مرحباً!", QPointF(w * 0.62, h * 0.30))

    def _hop(self, p, w, h, ground, t) -> None:
        self._flag(p, w, t < 0.18)
        up = _soft(min(1, max(0, (t - 0.18) / 0.14))) - _soft(min(1, max(0, (t - 0.55) / 0.12)))
        robot(p, w * 0.5, ground - up * h * 0.26)

    def _keys(self, p, w, h, ground, t) -> None:
        right = t < 0.5
        x = 0.3 + 0.4 * (_soft(t / 0.5) if right else 1 - _soft((t - 0.5) / 0.5))
        robot(p, w * x, ground, stride=t * 14)
        for i, on in ((0, not right), (1, right)):
            box = QRectF(w * 0.5 - 42 + i * 44, 14, 38, 34)
            p.setPen(QPen(QColor(BLUE), 2))
            p.setBrush(QColor(BLUE) if on else QColor("white"))
            p.drawRoundedRect(box, 8, 8)
            side = -1 if i == 0 else 1
            c = box.center()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("white") if on else QColor(BLUE))
            p.drawPolygon(QPolygonF([c + QPointF(side * 8, 0), c + QPointF(-side * 5, -8), c + QPointF(-side * 5, 8)]))

    def _bounce(self, p, w, h, ground, t) -> None:
        x = abs((t * 2) % 2 - 1)
        y = abs(math.sin(t * math.pi * 4))
        at = QPointF(24 + (w - 48) * x, ground - 16 - y * h * 0.5)
        p.setPen(QPen(QColor(DEEP), 2))
        p.setBrush(QColor("#4c97ff"))
        p.drawEllipse(at, 15, 15)
        p.setPen(QPen(QColor("white"), 2.5))
        p.drawArc(QRectF(at.x() - 9, at.y() - 9, 18, 18), 100 * 16, 70 * 16)

    def _square(self, p, w, h, ground, t) -> None:
        side = h * 0.5
        corners = [QPointF(w / 2 - side / 2, h * 0.16), QPointF(w / 2 + side / 2, h * 0.16),
                   QPointF(w / 2 + side / 2, h * 0.16 + side), QPointF(w / 2 - side / 2, h * 0.16 + side)]
        gone = min(4.0, t * 4.6)
        p.setPen(QPen(QColor(BLUE), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        at = corners[0]
        for i in range(4):
            part = min(1.0, max(0.0, gone - i))
            if part:
                a, b = corners[i], corners[(i + 1) % 4]
                at = a + (b - a) * part
                p.drawLine(a, at)
        p.save()
        p.translate(at)
        p.rotate(90 * min(3, int(gone)))
        p.setPen(QPen(QColor("white"), 2))
        p.setBrush(QColor("#4c97ff"))
        p.drawPolygon(QPolygonF([QPointF(15, 0), QPointF(-9, -10), QPointF(-4, 0), QPointF(-9, 10)]))
        p.restore()

    def _catch(self, p, w, h, ground, t) -> None:
        places = ((0.3, 0.45), (0.7, 0.3), (0.5, 0.6), (0.22, 0.28))
        i = int(t * 4)
        now = QPointF(w * places[i][0], h * places[i][1])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#e5484d"))
        for x in (-6, 6):
            p.drawEllipse(now + QPointF(x, 0), 12, 13)
        p.setBrush(QColor("#2fae5c"))
        p.drawEllipse(now + QPointF(6, -16), 6, 3.5)
        near = min(1.0, (t * 4 - i) * 1.6)
        before = QPointF(w * places[i - 1][0], h * places[i - 1][1])
        _hand(p, before + (now - before) * _soft(near) + QPointF(4, 6))
        _words(p, f"النقاط: {i}", QPointF(w * 0.5, h * 0.9), 17)

    def _edge(self, p, w, h, ground, t) -> None:
        go = min(1.0, t / 0.55)
        robot(p, w * 0.15 + (w * 0.85 - 26) * go - w * 0.0, ground, stride=go * 8 if go < 1 else 0, talk=go >= 1)
        if go >= 1:
            _bubble(p, "وصلت", QPointF(w * 0.62, h * 0.28))

    def _countdown(self, p, w, h, ground, t) -> None:
        left = max(0, 10 - int(t * 13))
        c = QPointF(w / 2, h * 0.40)
        p.setPen(QPen(QColor(LINE), 9))
        p.setBrush(QColor("white"))
        p.drawEllipse(c, h * 0.27, h * 0.27)
        p.setPen(QPen(QColor(BLUE if left > 3 else "#e5484d"), 9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        r = h * 0.27
        if left:
            p.drawArc(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), 90 * 16, -int(360 * 16 * left / 10))
        _words(p, str(left), c, 32)
        if not left:
            _words(p, "انتهى الوقت", QPointF(w / 2, h * 0.9), 18)

    def _guess(self, p, w, h, ground, t) -> None:
        said, answer = ((("5", "أكبر"), ("9", "أصغر"), ("8", "أحسنت!"))[min(2, int(t * 3))])
        robot(p, w * 0.24, ground, talk=True)
        _bubble(p, answer, QPointF(w * 0.48, h * 0.26))
        box = QRectF(w * 0.68, ground - 54, 70, 44)
        p.setPen(QPen(QColor(BLUE), 2))
        p.setBrush(QColor("white"))
        p.drawRoundedRect(box, 10, 10)
        _words(p, said, box.center(), 24)

    def _myblock(self, p, w, h, ground, t) -> None:
        for x, start in ((0.3, 0.08), (0.7, 0.5)):
            up = max(0.0, math.sin(min(1.0, max(0.0, (t - start) / 0.3)) * math.pi))
            robot(p, w * x, ground - up * h * 0.26)
            _words(p, "اقفز", QPointF(w * x, h * 0.92), 16)

    @staticmethod
    def _flag(p: QPainter, w: float, on: bool) -> None:
        p.setPen(QPen(QColor("#1d7a3e"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(w - 40, 16), QPointF(w - 40, 44))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#2fae5c") if on else QColor("#a9d9bb"))
        p.drawPolygon(QPolygonF([QPointF(w - 39, 16), QPointF(w - 16, 23), QPointF(w - 39, 31)]))
        if on:
            _hand(p, QPointF(w - 28, 26))


def paint_scene(p: QPainter, name: str, w: float, h: float, t: float) -> None:
    """One moment of a film, from 0 to 1."""
    p.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    if name in SCENES:
        draw(p, name, w, h, t)
    else:
        getattr(Film, f"_{name}")(Film, p, w, h, h * 0.80, t)


def _soft(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def _words(p: QPainter, text: str, at: QPointF, size: int) -> None:
    font = QFont(p.font())
    font.setPixelSize(size)
    font.setWeight(QFont.Weight.Bold)
    p.setFont(font)
    p.setPen(QColor(BLUE))
    p.drawText(QRectF(at.x() - 150, at.y() - 40, 300, 80), Qt.AlignmentFlag.AlignCenter, text)


def _bubble(p: QPainter, text: str, at: QPointF) -> None:
    font = QFont(p.font())
    font.setPixelSize(18)
    font.setWeight(QFont.Weight.Bold)
    p.setFont(font)
    wide = QFontMetricsF(font).horizontalAdvance(text) + 32
    path, tail = QPainterPath(), QPainterPath(at + QPointF(-wide / 2 + 14, 12))
    path.addRoundedRect(QRectF(at.x() - wide / 2, at.y() - 19, wide, 38), 18, 18)
    tail.lineTo(at + QPointF(-wide / 2 - 4, 32))
    tail.lineTo(at + QPointF(-wide / 2 + 32, 16))
    tail.closeSubpath()
    p.setPen(QPen(QColor(BLUE), 2))
    p.setBrush(QColor("white"))
    p.drawPath(path.united(tail))
    p.drawText(QRectF(at.x() - wide / 2, at.y() - 19, wide, 38), Qt.AlignmentFlag.AlignCenter, text)


def _hand(p: QPainter, at: QPointF) -> None:
    p.setPen(QPen(QColor("white"), 1.5))
    p.setBrush(QColor(INK))
    p.drawPolygon(QPolygonF([at + QPointF(*q) for q in ((0, 0), (0, 18), (5, 14), (8, 21), (11, 19), (8, 13), (14, 12))]))


def robot(p: QPainter, x: float, ground: float, stride: float = 0.0, talk: bool = False) -> None:
    """The sprite of the films."""
    p.save()
    p.translate(x, ground)
    p.setPen(QPen(QColor(DEEP), 2))
    swing = 5 * math.sin(stride * math.pi)
    p.setBrush(QColor(DEEP))
    for side in (-1, 1):
        p.drawRoundedRect(QRectF(side * 8 - 4 + side * swing, -10, 8, 10), 2, 2)
    p.setBrush(QColor("#4c97ff"))
    p.drawRoundedRect(QRectF(-17, -36, 34, 27), 7, 7)
    p.setBrush(QColor("white"))
    p.drawRoundedRect(QRectF(-20, -66, 40, 28), 9, 9)
    p.drawLine(QPointF(0, -66), QPointF(0, -74))
    p.setBrush(QColor(GOLD))
    p.drawEllipse(QPointF(0, -77), 4, 4)
    p.fillPath(gear(QPointF(0, -23), 8, 8), QColor("white"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(DEEP))
    for side in (-1, 1):
        p.drawEllipse(QPointF(side * 8, -54), 3.4, 3.8)
    p.drawRoundedRect(QRectF(-6, -46, 12, 5 if talk else 2.4), 2, 2)
    p.restore()


# ---------------------------------------------------------------- confetti

class Confetti(QWidget):
    """Falls over the window once and lets clicks through."""

    SECONDS = 3.2

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.clock, self._started = time.monotonic, 0.0
        self._bits: list[tuple] = []
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._step)
        self.hide()

    def burst(self, count: int = 90) -> None:
        dice, colors = random.Random(7), (BLUE, "#4c97ff", LINE, "#ffffff", GOLD)
        self._bits = [(dice.random(), dice.uniform(-0.6, 0), dice.uniform(0.35, 0.75), dice.uniform(0, 6.3), dice.uniform(5, 11),
                       dice.choice(colors), dice.random() < 0.25) for _ in range(count)]
        self._started = self.clock()
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self._timer.start()

    def _step(self) -> None:
        if self.clock() - self._started > self.SECONDS:
            self._timer.stop()
            self.hide()
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = self.clock() - self._started
        p.setOpacity(min(1.0, max(0.0, (self.SECONDS - t) / 0.7)))
        for x, y, speed, phase, size, color, is_gear in self._bits:
            at = QPointF(self.width() * x + 18 * math.sin(t * 3 + phase), self.height() * (y + speed * t))
            if is_gear:
                p.fillPath(gear(at, size, 8, t * 2 + phase), QColor(color))
                continue
            p.save()
            p.translate(at)
            p.rotate(math.degrees(phase + t * 4))
            p.setPen(QPen(QColor(LINE), 0.8))
            p.setBrush(QColor(color))
            p.drawRect(QRectF(-size / 2, -size / 4, size, size / 2))
            p.restore()
        p.end()

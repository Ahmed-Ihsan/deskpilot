"""The window's background: Suhail's sky, with the wind tower he comes from.

Night above, dusk at the horizon, and sand under the question field. The light at the horizon and the
star take the colour of the state, like his scarf. GNOME cannot blur what is behind a window, so
nothing here pretends to be frosted glass. The scene is painted once per size and colour.
"""

from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QFrame, QStyle, QWidget

from deskpilot.ui.theme import CYAN, DUSK, NIGHT, SAND, SAND_FAR, SKY, clamp_opacity

RADIUS = 20.0
#: Room under the horizon: the question field stands on the sand.
_GROUND = 122.0
_STARS = 46


class SkyCard(QFrame):
    def __init__(self, parent: QWidget | None = None, opacity: float = 0.88) -> None:
        super().__init__(parent)
        self._opacity = clamp_opacity(opacity)
        self._light = QColor(CYAN)
        self._scene: QPixmap | None = None
        self._quiet = False
        self._turn = QVariantAnimation(self)
        self._turn.setDuration(600)
        self._turn.valueChanged.connect(self._shine)

    @property
    def light(self) -> QColor:
        """The colour the horizon has, or is turning to."""
        running = self._turn.state() is QVariantAnimation.State.Running
        return QColor(self._turn.endValue() if running else self._light)

    def set_light(self, color: str | None) -> None:
        """``color`` of the state; None when idle."""
        wanted = QColor(color or CYAN)
        if wanted == self.light:
            return
        self._turn.stop()
        if self.isVisible() and self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration) > 0:
            self._turn.setStartValue(self._light)
            self._turn.setEndValue(wanted)
            self._turn.start()
        else:
            self._shine(wanted)

    def set_quiet(self, quiet: bool) -> None:
        """Let the tower and the star step back while there is text in front of them."""
        if quiet is not self._quiet:
            self._quiet = quiet
            self._scene = None
            self.update()

    def _shine(self, color: QColor) -> None:
        self._light = QColor(color)
        self._scene = None
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        ratio = self.devicePixelRatioF()
        if self._scene is None or self._scene.size() != self.size() * ratio:
            self._scene = QPixmap(self.size() * ratio)
            self._scene.setDevicePixelRatio(ratio)
            self._scene.fill(Qt.GlobalColor.transparent)
            painter = QPainter(self._scene)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._paint_scene(painter, float(self.width()), float(self.height()))
            painter.end()
        QPainter(self).drawPixmap(0, 0, self._scene)

    # ------------------------------------------------------------ the scene

    def _paint_scene(self, p: QPainter, w: float, h: float) -> None:
        card = QPainterPath()
        card.addRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), RADIUS, RADIUS)
        horizon = h - _GROUND
        p.setClipPath(card)

        sky = QLinearGradient(0, 0, 0, h)
        for stop, color in ((0.0, NIGHT), (max(0.05, (horizon - 90) / h), SKY), (min(0.99, (horizon + 6) / h), DUSK)):
            shade = QColor(color)
            shade.setAlphaF(self._opacity)
            sky.setColorAt(stop, shade)
        p.fillRect(QRectF(0, 0, w, h), sky)

        # The tower stands on the side that the bird does not take.
        left = self.layoutDirection() is Qt.LayoutDirection.RightToLeft
        x = w * 0.11 if left else w * 0.89
        self._paint_stars(p, w, horizon)
        self._paint_glow(p, QPointF(x, horizon), w)
        self._paint_dunes(p, w, h, horizon, x)
        p.setOpacity(0.4 if self._quiet else 1.0)
        self._paint_tower(p, x, horizon + 3)
        self._paint_suhail(p, QPointF(x + (24 if left else 14), horizon - 96))

        p.setOpacity(1.0)
        p.setClipping(False)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.drawPath(card)

    @staticmethod
    def _paint_stars(p: QPainter, w: float, horizon: float) -> None:
        places = random.Random(7)  # the same sky every time
        p.setPen(Qt.PenStyle.NoPen)
        for _ in range(_STARS):
            x, height, size = places.random() * w, places.random(), places.choice((0.5, 0.6, 0.8, 1.1))
            y = 8 + height * 420  # fixed places: a taller window uncovers more of them
            if y < horizon - 14:
                p.setBrush(QColor(255, 255, 255, round(40 + 80 * places.random())))
                p.drawEllipse(QPointF(x, y), size, size)

    def _paint_glow(self, p: QPainter, at: QPointF, w: float) -> None:
        p.save()
        p.translate(at)
        p.scale(1.0, 0.36)
        glow = QRadialGradient(QPointF(0, 0), w * 0.62)
        for stop, alpha in ((0.0, 0.50), (0.35, 0.24), (1.0, 0.0)):
            shade = QColor(self._light)
            shade.setAlphaF(alpha)
            glow.setColorAt(stop, shade)
        p.setBrush(glow)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(0, 0), w * 0.62, w * 0.62)
        p.restore()

    @staticmethod
    def _paint_dunes(p: QPainter, w: float, h: float, horizon: float, tower: float) -> None:
        for color, rise, phase in ((SAND_FAR, 0.0, 0.0), (SAND, 13.0, 2.1)):
            ridge = QPainterPath(QPointF(0, h))
            for i in range(41):
                x = w * i / 40
                hill = 7 * math.sin(x / w * math.tau * 0.9 + phase) + 3 * math.sin(x / w * math.tau * 2.3 + phase)
                if rise == 0.0:  # level ground for the tower to stand on
                    hill *= 1 - math.exp(-((x - tower) / 60) ** 2)
                ridge.lineTo(x, horizon + rise + hill)
            ridge.lineTo(w, h)
            p.fillPath(ridge, QColor(color))

    def _paint_tower(self, p: QPainter, x: float, ground: float) -> None:
        """A barjeel: solid below, open slots above that catch the wind, and the poles that brace it."""
        p.save()
        p.translate(x, ground)
        body = QPainterPath(QPointF(-15, 2))
        body.lineTo(-12.5, -66)
        body.lineTo(12.5, -66)
        body.lineTo(15, 2)
        body.closeSubpath()
        stone = QColor(SAND_FAR).darker(112)
        p.fillPath(body, stone)
        p.fillRect(QRectF(-14.5, -69.5, 29, 4), stone)
        for tooth in (-13.0, -4.5, 4.0):
            p.fillRect(QRectF(tooth, -73, 9 if tooth == 4.0 else 5, 4), stone)
        p.setPen(QPen(stone, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for y in (-36, -28):
            p.drawLine(QPointF(-18.5, y), QPointF(18.5, y))
        light = QColor(self._light)
        light.setAlphaF(0.75)
        for slot in (-9.0, -3.6, 1.8, 7.2):
            opening = QPainterPath()
            opening.addRoundedRect(QRectF(slot - 0.6, -61, 3, 20), 1.5, 1.5)
            p.fillPath(opening, light)
        p.restore()

    def _paint_suhail(self, p: QPainter, at: QPointF) -> None:
        """The star that the bird is named after."""
        halo = QRadialGradient(at, 17)
        near, far = QColor(self._light), QColor(self._light)
        near.setAlphaF(0.55)
        far.setAlphaF(0.0)
        halo.setColorAt(0, near)
        halo.setColorAt(1, far)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(at, 17, 17)
        star = QPainterPath(at + QPointF(0, -8))
        for i in range(1, 9):
            reach = 8 if i % 2 == 0 else 1.7
            turn = math.pi / 4 * i
            star.lineTo(at + QPointF(math.sin(turn) * reach, -math.cos(turn) * reach))
        p.fillPath(star, QColor("#ffffff"))

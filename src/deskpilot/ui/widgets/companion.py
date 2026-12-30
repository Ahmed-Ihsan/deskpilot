"""Luna or Leo, an owl chick with flying goggles, who keeps the user company.

It perches on the line under the header. Its scarf has the colour of the current state, it leans in
and moves with the user's voice, opens its beak with the words of the answer, and does small things
on its own while nothing happens. ``companion_mind`` decides; this file draws.
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QStyle, QWidget

from deskpilot.ui.theme import AMBER, accent

from .chrome import DragHeader
from .companion_mind import Act, CompanionMind, Mood, Pose
from .outfits import HATS, draw_hat, draw_neckwear

DOWN = "#fbf3e4"
DOWN_SHADE = "#dcc7a6"
#: Feathers of the hood and wings: brown for Luna, a lion's gold for Leo.
_FEATHERS = {"luna": ("#7a5640", "#94694d"), "leo": ("#a8692f", "#c98a45")}
INK = "#241a16"
BLUSH = "#f26d86"
BOW, BOW_SHADE = "#f58fc4", "#d9649f"

_SIZE = QSize(118, 118)
#: The drawing space: 100 wide, feet at y = 96.
_FEET = 96.0
_FIGURE = 0.84
#: Time between frames: breathing and dozing need fewer than waving and talking.
_FRAME_MS, _CALM_MS, _ASLEEP_MS = 33, 55, 90


class Companion(DragHeader):
    """Dragging it moves the window like the header does; a click starts or ends a talk with it."""

    clicked = Signal()

    SIZE = _SIZE
    #: distance from the widget's top to the line it stands on
    PERCH = round(_FEET / 100 * _SIZE.height())

    def __init__(self, parent: QWidget | None = None, mind: CompanionMind | None = None, who: str = "luna",
                 outfit: str = "none", side: int = _SIZE.width()) -> None:
        super().__init__(parent)
        self.setFixedSize(side, side)
        self.who, self.outfit = who, outfit
        self._hood, self._hood_light = (QColor(c) for c in _FEATHERS[who])
        self._calm = accent()
        self.mind = mind or CompanionMind()
        self._pose = Pose()
        self._scarf = QColor(self._calm)
        self._scarf_now = QColor(self._calm)
        self._pressed_at: QPoint | None = None
        self._last_frame = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(_FRAME_MS)
        self._timer.timeout.connect(self._next_frame)

    # ------------------------------------------------------------ public

    def set_mood(self, mood: Mood, color: str | None) -> None:
        self.mind.set_mood(mood)
        self._scarf = QColor(color or self._calm)
        self._settle()

    def play(self, act: Act) -> None:
        self.mind.play(act)
        self._settle()

    def wear(self, outfit: str) -> None:
        self.outfit = outfit
        self.play(Act.PROUD)

    def _settle(self) -> None:
        """Without animations, go straight to the new pose and stay there."""
        if self._animated():
            return
        for _ in range(20):
            self._pose = self.mind.tick(0.05)
        self._scarf_now = QColor(self._scarf)
        self.update()

    # ------------------------------------------------------------ time

    def _animated(self) -> bool:
        return self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration) > 0

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._last_frame = time.monotonic()
        self.mind.notice()
        if self._animated():
            self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._timer.stop()  # costs nothing while the window is hidden
        super().hideEvent(event)

    def _next_frame(self) -> None:
        now = time.monotonic()
        self._watch_pointer()
        self._pose = self.mind.tick(now - self._last_frame)
        self._last_frame = now
        calm = self.mind.mood is Mood.IDLE and self.mind.act is None
        self._timer.setInterval(_ASLEEP_MS if self.mind.mood is Mood.ASLEEP else _CALM_MS if calm else _FRAME_MS)
        self._scarf_now = _blend(self._scarf_now, self._scarf, 0.18)
        self.update()

    def _watch_pointer(self) -> None:
        """Follow the pointer with its eyes while it is over the window."""
        window = self.window()
        pointer = QCursor.pos()
        if self.mind.mood is Mood.IDLE and self.mind.act is None and window.geometry().contains(pointer):
            away = pointer - self.mapToGlobal(self.rect().center())
            self.mind.look_at(away.x() / 160, away.y() / 120)
        else:
            self.mind.look_away()

    # ------------------------------------------------------------ mouse

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        self._pressed_at = event.globalPosition().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        moved = event.globalPosition().toPoint() - (self._pressed_at or QPoint())
        super().mouseReleaseEvent(event)
        if self._pressed_at is not None and moved.manhattanLength() < 5:
            self.mind.notice()
            self.play(Act.HAPPY)
            self.clicked.emit()
        self._pressed_at = None

    # ------------------------------------------------------------ drawing

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(self.width() / 100, self.height() / 100)
        self._draw(painter, self._pose)
        painter.end()

    def _draw(self, p: QPainter, pose: Pose) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        # Room above for hops and stretches.
        p.translate(50, _FEET)
        p.scale(_FIGURE, _FIGURE)
        p.translate(-50, -_FEET)
        self._draw_feet(p, pose)
        p.save()
        # Lean and stretch around the feet, so it never slides off its perch.
        p.translate(50, _FEET - 3 - pose.lift)
        p.rotate(pose.lean)
        p.scale(1 - pose.stretch * 0.6, 1 + pose.stretch)
        p.translate(-50, -(_FEET - 3))
        self._draw_scarf_tails(p, pose)
        self._draw_tail(p)
        self._draw_body(p)
        self._draw_wing(p, pose.left_wing, mirrored=False)
        self._draw_wing(p, pose.right_wing, mirrored=True)
        self._draw_scarf_band(p)
        draw_neckwear(p, self.outfit)
        self._draw_hood(p)
        if self.outfit in HATS:
            draw_hat(p, self.outfit)
        else:
            self._draw_goggles(p)
        if self.who == "luna":
            self._draw_bow(p)
        self._draw_face(p, pose)
        p.restore()
        self._draw_signs(p, pose)

    def _draw_feet(self, p: QPainter, pose: Pose) -> None:
        p.setPen(QPen(QColor(AMBER), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for x in (42, 58):
            y = _FEET - pose.lift
            for toe in (-3.2, 0, 3.2):
                p.drawLine(QPointF(x, y - 3.5), QPointF(x + toe, y))
        p.setPen(Qt.PenStyle.NoPen)

    def _draw_tail(self, p: QPainter) -> None:
        tail = QPainterPath(QPointF(27, 72))
        tail.cubicTo(21, 80, 17, 86, 18, 90)
        tail.cubicTo(25, 91, 32, 89, 38, 84)
        p.fillPath(tail, self._hood)

    def _draw_body(self, p: QPainter) -> None:
        body = QPainterPath(QPointF(50, 22))
        body.cubicTo(70, 22, 78, 38, 77, 58)
        body.cubicTo(77, 82, 66, 93, 50, 93)
        body.cubicTo(34, 93, 23, 82, 23, 58)
        body.cubicTo(22, 38, 30, 22, 50, 22)
        light = QRadialGradient(QPointF(44, 42), 56)
        light.setColorAt(0, QColor(DOWN))
        light.setColorAt(0.65, QColor(DOWN))
        light.setColorAt(1, QColor(DOWN_SHADE))
        p.fillPath(body, light)
        # An owl's speckled breast.
        p.setPen(QPen(self._hood_light, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for x, y in ((43, 78), (50, 81), (57, 78), (46.5, 85), (53.5, 85)):
            p.drawLine(QPointF(x - 1.5, y), QPointF(x, y + 1.7))
            p.drawLine(QPointF(x, y + 1.7), QPointF(x + 1.5, y))
        p.setPen(Qt.PenStyle.NoPen)

    def _draw_wing(self, p: QPainter, raised: float, mirrored: bool) -> None:
        p.save()
        if mirrored:
            p.translate(100, 0)
            p.scale(-1, 1)
        p.translate(27, 62)
        p.rotate(8 + 128 * raised)
        wing = QPainterPath(QPointF(-2, -5))
        wing.cubicTo(-10, 2, -10, 17, -3, 25)
        wing.cubicTo(1, 24, 3, 21, 3.5, 18)
        wing.cubicTo(7, 13, 7, 2, 3, -4)
        wing.closeSubpath()
        shade = QLinearGradient(0, -5, 0, 25)
        shade.setColorAt(0, self._hood_light)
        shade.setColorAt(1, self._hood)
        p.fillPath(wing, shade)
        p.setPen(QPen(QColor(DOWN_SHADE), 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(-3.5, 13), QPointF(-2.5, 20))
        p.drawLine(QPointF(0.6, 12), QPointF(0.4, 18))
        p.restore()

    def _draw_scarf_tails(self, p: QPainter, pose: Pose) -> None:
        """Two ends that trail to the side, waving with the ``scarf`` value."""
        dark = self._scarf_now.darker(118)
        for delay, drop, color in ((0.6, 7.0, dark), (0.0, 0.0, self._scarf_now)):
            flutter = pose.scarf
            swing = math.sin(self.mind.time * (3 + 7 * flutter) + delay)
            end = QPointF(12 - 8 * flutter, 72 + drop - 9 * flutter + 5 * flutter * swing)
            bend = QPointF(20, 62 + drop * 0.5 - 5 * flutter * swing)
            ribbon = QPainterPath(QPointF(32, 61))
            ribbon.quadTo(bend, end)
            p.strokePath(ribbon, QPen(color, 6.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))

    def _draw_scarf_band(self, p: QPainter) -> None:
        band = QPainterPath(QPointF(24, 59))
        band.quadTo(50, 73, 76, 59)
        p.strokePath(band, QPen(self._scarf_now, 7.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        fold = QPainterPath(QPointF(31, 63))
        fold.quadTo(50, 71, 69, 63)
        p.strokePath(fold, QPen(self._scarf_now.darker(118), 1.3))

    def _draw_hood(self, p: QPainter) -> None:
        hood = QPainterPath(QPointF(27, 41))
        hood.cubicTo(27, 26, 38, 20.5, 50, 20.5)
        hood.cubicTo(62, 20.5, 73, 26, 73, 41)
        hood.cubicTo(66, 34, 57, 33, 50, 38)
        hood.cubicTo(43, 33, 34, 34, 27, 41)
        p.fillPath(hood, self._hood)
        if self.outfit in HATS:
            return
        tuft = QPainterPath(QPointF(48, 22))
        tuft.cubicTo(46, 15, 50, 12, 55, 12.5)
        tuft.cubicTo(51.5, 15, 52, 18, 54, 22)
        p.fillPath(tuft, self._hood)
        if self.who == "leo":  # it never lies flat
            for side in (-1, 1):
                wisp = QPainterPath(QPointF(50 + side * 5, 23))
                wisp.quadTo(50 + side * 7, 16, 50 + side * 13, 15.5)
                wisp.quadTo(50 + side * 11, 19, 50 + side * 11, 24)
                p.fillPath(wisp, self._hood)

    def _draw_goggles(self, p: QPainter) -> None:
        """Pushed up on the forehead. Leo wears Layla's star on the strap."""
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(INK), 3.0))
        strap = QPainterPath(QPointF(28.5, 34))
        strap.quadTo(50, 21, 71.5, 34)
        p.drawPath(strap)
        for x in (41.5, 58.5):
            glass = QRadialGradient(QPointF(x - 2, 25), 9)
            glass.setColorAt(0, QColor("#e9fbff"))
            glass.setColorAt(1, QColor("#6fbfd6"))
            p.setBrush(glass)
            p.setPen(QPen(QColor(AMBER), 2.2))
            p.drawEllipse(QPointF(x, 27.5), 6.6, 5.8)
        p.setPen(Qt.PenStyle.NoPen)
        if self.who == "leo":
            star = QPainterPath()
            for i in range(10):
                far = 4.6 if i % 2 == 0 else 2.0
                angle = math.pi * i / 5 - math.pi / 2
                point = QPointF(70.5 + far * math.cos(angle), 31.5 + far * math.sin(angle))
                star.lineTo(point) if i else star.moveTo(point)
            star.closeSubpath()
            p.fillPath(star, QColor("#ffe08a"))
            p.strokePath(star, QPen(QColor("#d99a35"), 0.7))

    def _draw_bow(self, p: QPainter) -> None:
        """Layla's bow, tied to the feathers on her head. It flutters a little with the scarf."""
        p.save()
        p.translate(*((74, 25) if self.outfit in HATS else (70, 18.5)))
        p.rotate(28 + 3 * math.sin(self.mind.time * 2.2) * self._pose.scarf)
        for side in (-1, 1):
            tail = QPainterPath(QPointF(0, 1))
            tail.cubicTo(side * 3, 5, side * 4, 8, side * 7.5, 11)
            tail.lineTo(side * 3.2, 11.6)
            tail.cubicTo(side * 1.5, 8, side * 0.5, 5, 0, 1)
            p.fillPath(tail, QColor(BOW_SHADE))
            loop = QPainterPath(QPointF(0, 0))
            loop.cubicTo(side * 4, -8, side * 13, -9.5, side * 13.5, -3)
            loop.cubicTo(side * 14, 4.5, side * 6, 6, 0, 0)
            shade = QLinearGradient(0, 0, side * 13, 0)
            shade.setColorAt(0, QColor(BOW_SHADE))
            shade.setColorAt(0.45, QColor(BOW))
            shade.setColorAt(1, QColor("#ffb9dd"))
            p.fillPath(loop, shade)
        p.setBrush(QColor(BOW))
        p.setPen(QPen(QColor(BOW_SHADE), 0.8))
        p.drawEllipse(QPointF(0, 0), 3.2, 3.6)
        p.setPen(Qt.PenStyle.NoPen)
        p.restore()

    def _draw_face(self, p: QPainter, pose: Pose) -> None:
        # The head turns: everything on the face moves a little with the look.
        p.translate(pose.look_x * 2.6, pose.look_y * 1.8)
        for side in (-1, 1):
            x = 50 + side * 12.5
            blush = QColor(BLUSH)
            blush.setAlphaF(min(1.0, (0.62 if self.who == "luna" else 0.34) + 0.4 * max(pose.smile, 0.0) + 0.5 * max(pose.blush, 0.0)))
            p.setBrush(blush)
            wide = 1.12 + 0.35 * pose.blush
            p.drawEllipse(QPointF(50 + side * 20, 55), 4.4 * wide, 2.8 * wide)
            self._draw_eye(p, x, 46.5, pose)
            if pose.frown > 0.05:
                p.setPen(QPen(self._hood, 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(x - side * 5, 38.5 - 2.5 * pose.frown), QPointF(x + side * 5, 38.5 + pose.frown))
                p.setPen(Qt.PenStyle.NoPen)
        self._draw_beak(p, pose)

    def _draw_eye(self, p: QPainter, x: float, y: float, pose: Pose) -> None:
        openness = pose.eyes * (1 - pose.smile)
        if openness < 0.22:
            # Closed: an arch when happy, a soft curve when blinking or asleep.
            bend = -5.5 if pose.smile > 0.5 else 3.6
            lid = QPainterPath(QPointF(x - 5, y + (2 if bend < 0 else 0)))
            lid.quadTo(x, y + bend, x + 5, y + (2 if bend < 0 else 0))
            p.strokePath(lid, QPen(QColor(INK), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            return
        height = 6.9 * min(openness, 1.2)
        p.setBrush(QColor(AMBER))
        p.drawEllipse(QPointF(x, y), 7.6, height + 0.8)
        p.setBrush(QColor(INK))
        p.drawEllipse(QPointF(x + pose.look_x * 1.1, y + pose.look_y * 0.9), 6.4, height - 0.4)
        p.setBrush(QColor("white"))
        shine_x, shine_y = x + pose.look_x * 2.4 - 1.9, y + pose.look_y * 1.8 - height * 0.36
        p.drawEllipse(QPointF(shine_x, shine_y), 2.2, 2.2 * min(1.0, openness))
        p.drawEllipse(QPointF(shine_x + 4.2, shine_y + height * 0.72), 1.0, 1.0)

    def _draw_beak(self, p: QPainter, pose: Pose) -> None:
        gape = 5.5 * pose.beak
        if gape > 0.4:
            lower = QPainterPath(QPointF(46.4, 53.5))
            lower.quadTo(50, 56 + gape * 1.7, 53.6, 53.5)
            p.fillPath(lower, QColor("#b5483a"))
            p.strokePath(lower, QPen(QColor("#d99a35"), 1.6))
        upper = QPainterPath(QPointF(44.6, 52.5))
        upper.quadTo(50, 47.5 - gape * 0.25, 55.4, 52.5)
        upper.quadTo(52.6, 54.5, 50.4, 58.5 - gape * 0.35)
        upper.quadTo(47.6, 54.5, 44.6, 52.5)
        p.fillPath(upper, QColor(AMBER))

    def _draw_signs(self, p: QPainter, pose: Pose) -> None:
        """Sound waves while it listens, z's while it sleeps, hearts when it is fond of you."""
        if pose.heart > 0.05:
            for i in range(3):
                rise = (self.mind.time * 0.55 + i / 3) % 1.0
                color = QColor("#ff8fa3")
                color.setAlphaF(math.sin(math.pi * rise) * min(1.0, pose.heart))
                x, y, r = 80 + 7 * math.sin(5 * rise + 2 * i), 40 - 34 * rise, 2.4 + 1.6 * rise
                heart = QPainterPath(QPointF(x, y + r * 1.5))
                heart.cubicTo(x - r * 2.4, y - r * 0.2, x - r * 1.1, y - r * 1.9, x, y - r * 0.6)
                heart.cubicTo(x + r * 1.1, y - r * 1.9, x + r * 2.4, y - r * 0.2, x, y + r * 1.5)
                p.fillPath(heart, color)
        if pose.hearing > 0.03:
            for ring in range(3):
                strength = max(0.0, min(1.0, pose.hearing * 3 - ring))
                if strength <= 0:
                    continue
                color = QColor(self._scarf_now)
                color.setAlphaF(0.9 * strength)
                p.setPen(QPen(color, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                radius = 7 + 5 * ring
                p.drawArc(QRectF(84 - radius, 33 - radius, 2 * radius, 2 * radius), -42 * 16, 84 * 16)
        if pose.sleep > 0.3:
            font = QFont(self.font())
            font.setBold(True)
            for i in range(2):
                rise = (self.mind.time * 0.28 + i * 0.5) % 1.0
                color = QColor(self._scarf_now)
                color.setAlphaF(math.sin(math.pi * rise) * pose.sleep)
                font.setPixelSize(round(8 + 6 * rise))
                p.setFont(font)
                p.setPen(color)
                p.drawText(QPointF(75 + 8 * rise + 2 * math.sin(6 * rise), 30 - 20 * rise), "z")


def _blend(now: QColor, target: QColor, share: float) -> QColor:
    return QColor.fromRgbF(*(a + (b - a) * share for a, b in zip(now.getRgbF()[:3], target.getRgbF()[:3], strict=True)))

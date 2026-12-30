"""What the companion wears for its specialty. Drawn in the same 100x100 space as the companion."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen

#: Outfits that take the place of the goggles.
HATS = frozenset({"graduate", "headset", "beret", "chef", "helmet", "engineer"})

_CAP, _CAP_LIGHT = QColor("#2b2f63"), QColor("#454b8f")
_GOLD, _GOLD_DARK = QColor("#f6c263"), QColor("#d99a35")


def draw_hat(p: QPainter, outfit: str) -> None:
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    {"graduate": _graduate, "headset": _headset, "beret": _beret, "chef": _chef, "helmet": _helmet, "engineer": _engineer}[outfit](p)
    p.restore()


def draw_neckwear(p: QPainter, outfit: str) -> None:
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    if outfit == "tie":
        _tie(p)
    elif outfit == "doctor":
        _stethoscope(p)
    p.restore()


def _shape(*points: tuple[float, float]) -> QPainterPath:
    path = QPainterPath(QPointF(*points[0]))
    for point in points[1:]:
        path.lineTo(*point)
    path.closeSubpath()
    return path


def _graduate(p: QPainter) -> None:
    band = QPainterPath(QPointF(32, 20))
    band.lineTo(33, 29)
    band.quadTo(50, 22.5, 67, 29)
    band.lineTo(68, 20)
    band.closeSubpath()
    p.fillPath(band, _CAP)
    p.fillPath(_shape((50, 4.5), (80, 14.5), (50, 24.5), (20, 14.5)), _CAP_LIGHT)
    p.fillPath(_shape((20, 14.5), (50, 24.5), (80, 14.5), (80, 16.3), (50, 26.3), (20, 16.3)), _CAP)
    cord = QPainterPath(QPointF(50, 14.5))
    cord.quadTo(36, 15.5, 27, 18.5)
    cord.lineTo(26.5, 28)
    p.strokePath(cord, QPen(_GOLD, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.fillPath(_shape((25, 27), (28, 27), (29.3, 35), (23.7, 35)), _GOLD)
    p.setBrush(_GOLD)
    p.drawEllipse(QPointF(50, 14.5), 1.7, 1.2)


def _headset(p: QPainter) -> None:
    bow = QPainterPath(QPointF(24.5, 43))
    bow.cubicTo(24, 10, 76, 10, 75.5, 43)
    p.strokePath(bow, QPen(_CAP_LIGHT, 4.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.strokePath(bow, QPen(QColor("#8d93d6"), 1.2))
    boom = QPainterPath(QPointF(25, 50))
    boom.quadTo(26, 60, 37, 60.5)
    p.strokePath(boom, QPen(_CAP, 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.setBrush(_GOLD)
    p.drawEllipse(QPointF(38, 60.5), 2.5, 1.9)
    for x in (24, 76):
        cup = QPainterPath()
        cup.addRoundedRect(QRectF(x - 5, 37, 10, 16), 4.6, 4.6)
        p.fillPath(cup, _CAP)
        p.setBrush(_GOLD)
        p.drawEllipse(QPointF(x, 45), 2.1, 2.9)


def _beret(p: QPainter) -> None:
    p.save()
    p.translate(47, 19)
    p.rotate(-10)
    felt = QLinearGradient(0, -12, 0, 9)
    felt.setColorAt(0, QColor("#e4576f"))
    felt.setColorAt(1, QColor("#b83a57"))
    cloth = QPainterPath(QPointF(-25, 6))
    cloth.cubicTo(-33, -5, -14, -14, 4, -12.5)
    cloth.cubicTo(20, -11, 27, -3, 21, 6)
    cloth.cubicTo(8, 1.5, -10, 1.5, -25, 6)
    p.fillPath(cloth, felt)
    p.strokePath(_curve((-22, 6.4), (-2, 1.2), (20, 6.2)), QPen(QColor("#8f2c45"), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.setPen(QPen(QColor("#b83a57"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(1, -12), QPointF(2.5, -15.5))
    p.restore()
    # A pencil behind the ear.
    p.save()
    p.translate(27, 37)
    p.rotate(-62)
    p.fillRect(QRectF(-9, -1.5, 15, 3), _GOLD)
    p.fillPath(_shape((6, -1.5), (10, 0), (6, 1.5)), QColor("#fbe3bd"))
    p.fillPath(_shape((8.6, -0.5), (10, 0), (8.6, 0.5)), QColor("#241a16"))
    p.fillRect(QRectF(-11, -1.5, 2.4, 3), QColor("#f58fc4"))
    p.restore()


def _curve(start: tuple[float, float], bend: tuple[float, float], end: tuple[float, float]) -> QPainterPath:
    path = QPainterPath(QPointF(*start))
    path.quadTo(QPointF(*bend), QPointF(*end))
    return path


def _chef(p: QPainter) -> None:
    white, shade = QColor("#ffffff"), QColor("#d9def0")
    p.setBrush(white)
    for x, y, r in ((37, 13, 8.5), (50, 9.5, 9.5), (63, 13, 8.5)):
        p.drawEllipse(QPointF(x, y), r, r)
    p.fillPath(_shape((34, 14), (66, 14), (65, 27), (35, 27)), white)
    p.setPen(QPen(shade, 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for x in (42, 50, 58):
        p.drawLine(QPointF(x, 15), QPointF(x, 21))
    p.drawPath(_curve((35, 25), (50, 21), (65, 25)))


def _engineer(p: QPainter) -> None:
    """The helmet of the Engineer Scientific Club: white, with its blue and a gear."""
    _shell(p, QColor("#ffffff"), QColor("#cfdaf2"), QColor("#1a3b9d"), QColor("#b4c4ea"))
    teeth = QPainterPath()
    for i in range(16):
        far = 5.0 if i % 4 in (0, 1) else 3.7
        angle = math.pi * i / 8
        point = QPointF(50 + far * math.cos(angle), 15 + far * math.sin(angle))
        teeth.lineTo(point) if i else teeth.moveTo(point)
    teeth.closeSubpath()
    p.fillPath(teeth, QColor("#1a3b9d"))
    p.setBrush(QColor("#ffffff"))
    p.drawEllipse(QPointF(50, 15), 1.7, 1.7)


def _helmet(p: QPainter) -> None:
    _shell(p, QColor("#ffd77a"), _GOLD_DARK, _GOLD, _GOLD_DARK)


def _shell(p: QPainter, bright: QColor, dark: QColor, brim: QColor, ridge: QColor) -> None:
    shell = QPainterPath(QPointF(28, 28))
    shell.cubicTo(28, 3, 72, 3, 72, 28)
    shell.quadTo(50, 21, 28, 28)
    light = QLinearGradient(28, 6, 72, 28)
    light.setColorAt(0, bright)
    light.setColorAt(1, dark)
    p.fillPath(shell, light)
    p.strokePath(_curve((25, 29), (50, 20.5), (75, 29)), QPen(brim, 4.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.strokePath(_curve((44, 9), (42, 15), (42, 21)), QPen(ridge, 1.6))
    p.strokePath(_curve((56, 9), (58, 15), (58, 21)), QPen(ridge, 1.6))


def _tie(p: QPainter) -> None:
    p.fillPath(_shape((46.5, 68.5), (53.5, 68.5), (52, 73.5), (48, 73.5)), _CAP)
    p.fillPath(_shape((48, 73.5), (52, 73.5), (55.5, 86), (50, 91), (44.5, 86)), _CAP_LIGHT)
    p.setPen(QPen(_GOLD, 1.3))
    for y in (78, 82.5):
        p.drawLine(QPointF(47, y + 1.6), QPointF(52.6, y - 1.2))


def _stethoscope(p: QPainter) -> None:
    tube = QPen(_CAP_LIGHT, 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.strokePath(_curve((35, 67), (38, 80), (50, 80)), tube)
    p.strokePath(_curve((65, 67), (62, 80), (50, 80)), tube)
    p.strokePath(_curve((50, 80), (51, 87), (58, 87)), tube)
    p.setBrush(QColor("#c9d2ea"))
    p.setPen(QPen(_CAP, 1.1))
    p.drawEllipse(QPointF(61, 86.5), 3.7, 3.7)
    p.setBrush(_GOLD)
    p.drawEllipse(QPointF(61, 86.5), 1.5, 1.5)

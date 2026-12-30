"""Live dials for this computer: processor, memory, graphics, graphics memory and disk."""

from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from deskpilot.core.system_status import Finding, SystemStatus, findings, size
from deskpilot.ui.strings import Translate
from deskpilot.ui.theme import AMBER, MUTED, RED, TEXT, accent, px

_LEVEL_COLOR = {"warn": AMBER, "bad": RED}
#: What the edges of the window take, for before the panel is laid out.
_WINDOW, _EDGES = 520, 34
_RING, _LEAD_RING = 60.0, 74.0
_DIAL_HEIGHT = 114
_START, _SWEEP = 225, 270  # degrees; the gap is at the bottom


def phrase(finding: Finding, translate: Translate) -> str:
    """One finding in the user's language, with the program behind it if there is one."""
    by = translate("mostly", name=finding.cause) if finding.cause else ""
    return translate(f"strain_{finding.kind}", n=f"{finding.value:.0f}", where=finding.detail) + by


class Dial(QWidget):
    """One gauge. ``value`` is None when there is nothing to measure."""

    def __init__(self, label: str) -> None:
        super().__init__()
        self.fit_text()
        self.ring = _RING
        self.label = label
        self.value: float | None = None
        self.note = ""
        self.color = accent()
        self._shown = 0.0
        self._glide = QVariantAnimation(self)
        self._glide.setDuration(450)
        self._glide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._glide.valueChanged.connect(self._move_to)

    def fit_text(self) -> None:
        self.setFixedHeight(px(_DIAL_HEIGHT))
        self.update()

    def show_value(self, value: float | None, note: str, color: str) -> None:
        self.value, self.note, self.color = value, note, color
        words = f"{self.label}: {'-' if value is None else f'{value:.0f}%'} {note}"
        self.setAccessibleName(words)
        self.setToolTip(words)
        self._glide.stop()
        self._glide.setStartValue(self._shown)
        self._glide.setEndValue(float(value or 0.0))
        if self.isVisible():
            self._glide.start()
        else:
            self._move_to(float(value or 0.0))

    def _move_to(self, shown: float) -> None:
        self._shown = shown
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        larger = self.height() / _DIAL_HEIGHT  # drawn in the usual size and enlarged as a whole
        p.scale(larger, larger)
        width = self.width() / larger
        side, foot = self.ring, 79.0  # all dials stand on one line, the large one rises above it
        ring = QRectF((width - side) / 2, foot - side + 4, side, side)
        thick = side / 9
        track = QColor("#ffffff")
        track.setAlpha(38)
        p.setPen(QPen(track, thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(ring, _START * 16, -_SWEEP * 16)
        if self.value is not None:
            share = min(100.0, max(0.5, self._shown)) / 100
            p.setPen(QPen(QColor(self.color), thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(ring, _START * 16, -round(_SWEEP * 16 * share))
            # A point of light at the end of the arc, like the star over the tower.
            turn = math.radians(_START - _SWEEP * share)
            tip = ring.center() + QPointF(math.cos(turn), -math.sin(turn)) * (side / 2)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(tip, thick * 0.27, thick * 0.27)
            p.setBrush(Qt.BrushStyle.NoBrush)
        font = QFont(self.font())
        font.setPixelSize(round(side * 0.30))
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(QColor(TEXT if self.value is not None else MUTED))
        p.drawText(ring, Qt.AlignmentFlag.AlignCenter, "–" if self.value is None else f"{self._shown:.0f}")
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.Normal)
        p.setFont(font)
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(0, foot - 4, width, 16), Qt.AlignmentFlag.AlignCenter, self.note)
        font.setPixelSize(12)
        p.setFont(font)
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(0, foot + 14, width, 20), Qt.AlignmentFlag.AlignCenter, self.label)


class SystemPanel(QWidget):
    def __init__(self, translate: Translate) -> None:
        super().__init__()
        self._t = translate
        self.dials = {name: Dial(translate(f"dial_{name}")) for name in ("cpu", "memory", "gpu", "vram", "disk")}
        row = QHBoxLayout()
        row.setSpacing(4)
        for dial in self.dials.values():
            row.addWidget(dial, 1)
        self._row = row
        self.setObjectName("panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.verdict = QLabel()
        self.verdict.setObjectName("verdict")
        self.busiest = QLabel()
        self.busiest.setObjectName("screenNote")
        for label in (self.verdict, self.busiest):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)  # program names are untrusted
        column = QVBoxLayout(self)
        column.setContentsMargins(10, 10, 10, 12)
        column.setSpacing(4)
        column.addLayout(row)
        column.addWidget(self.verdict)
        column.addWidget(self.busiest)
        self.hide()

    def show_status(self, status: SystemStatus) -> list[Finding]:
        """Update everything; returns what is under strain."""
        strain = findings(status)
        levels = {"cpu": ("cpu", "cpu_heat"), "memory": ("memory", "swap"), "gpu": ("gpu", "gpu_heat"), "vram": ("vram",),
                  "disk": ("disk", "disk_wait")}

        def color(dial: str) -> str:
            found = [f.level for f in strain if f.kind in levels[dial]]
            return _LEVEL_COLOR["bad" if "bad" in found else "warn"] if found else accent()

        def heat(value: float | None) -> str:
            return f"{value:.0f}°" if value is not None else ""

        gpu = status.gpu if status.gpu is not None and not status.gpu.asleep else None
        asleep = self._t("gpu_asleep") if status.gpu is not None and status.gpu.asleep else ""
        fullest = max(status.disks, key=lambda d: d.used / d.total if d.total else 0, default=None)
        self.dials["cpu"].show_value(status.cpu, heat(status.cpu_heat), color("cpu"))
        self.dials["memory"].show_value(status.memory, size(status.memory_used), color("memory"))
        self.dials["gpu"].show_value(gpu.used if gpu else None, heat(gpu.heat) if gpu else asleep, color("gpu"))
        self.dials["vram"].show_value(status.vram if gpu else None, size(gpu.vram_used) if gpu else "", color("vram"))
        self.dials["disk"].show_value(100 * fullest.used / fullest.total if fullest and fullest.total else None,
                                      size(fullest.total - fullest.used) if fullest else "", color("disk"))
        self.dials["disk"].setToolTip(self._t("disk_free", n=size(fullest.total - fullest.used)) if fullest else "")

        lead = next((dial for dial, kinds in levels.items() if strain and strain[0].kind in kinds), "")
        for i, (name, dial) in enumerate(self.dials.items()):
            dial.ring = _LEAD_RING if name == lead else _RING  # what needs attention is the largest
            self._row.setStretch(i, 6 if name == lead else 5)
        if strain:
            worst = strain[0]
            self.verdict.setText(phrase(worst, self._t))
            self.verdict.setStyleSheet(f"color: {_LEVEL_COLOR[worst.level]};")
        else:
            self.verdict.setText(self._t("calm"))
            self.verdict.setStyleSheet("")
        parts = []
        if apps := status.busiest("cpu", 2):
            parts.append(self._t("top_cpu", names=self._list(f"{a.name} {a.cpu:.0f}%" for a in apps)))
        if apps := status.busiest("memory", 2):
            parts.append(self._t("top_memory", names=self._list(f"{a.name} {size(a.memory)}" for a in apps)))
        self.busiest.setText("\n".join(parts))
        self.busiest.setVisible(bool(parts))
        self._fit()
        return strain

    def fit_text(self) -> None:
        """Another text size was chosen."""
        for dial in self.dials.values():
            dial.fit_text()
        if self.layout().hasHeightForWidth():  # not before the first numbers
            self._fit()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width() and self.layout().hasHeightForWidth():
            self._fit()  # the lines wrap elsewhere

    def _fit(self) -> None:
        """Take exactly the height the wrapped lines need; Qt's own guess lets them cover the dials."""
        for label in (self.verdict, self.busiest):
            label.ensurePolished()  # else the first lines are measured in another font
        self.layout().invalidate()
        self.setFixedHeight(self.layout().heightForWidth(self.width() if self.isVisible() else px(_WINDOW) - _EDGES))
        self.layout().activate()

    def _list(self, names) -> str:
        # Each name keeps its own direction inside an Arabic line.
        return self._t("and").join(f"⁨{name}⁩" for name in names)

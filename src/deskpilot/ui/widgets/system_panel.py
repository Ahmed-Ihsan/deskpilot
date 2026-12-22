"""Live dials for this computer: processor, memory, graphics, graphics memory and disk."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from deskpilot.core.system_status import Finding, SystemStatus, findings, size
from deskpilot.ui.strings import Translate
from deskpilot.ui.theme import AMBER, CYAN, MUTED, RED, TEXT

_LEVEL_COLOR = {"warn": AMBER, "bad": RED}
#: Inner width of the window, for before the panel is laid out.
_WIDTH = 486
_START, _SWEEP = 225, 270  # degrees; the gap is at the bottom


def phrase(finding: Finding, translate: Translate) -> str:
    """One finding in the user's language, with the program behind it if there is one."""
    by = translate("mostly", name=finding.cause) if finding.cause else ""
    return translate(f"strain_{finding.kind}", n=f"{finding.value:.0f}", where=finding.detail) + by


class Dial(QWidget):
    """One gauge. ``value`` is None when there is nothing to measure."""

    def __init__(self, label: str) -> None:
        super().__init__()
        self.setFixedHeight(92)
        self.label = label
        self.value: float | None = None
        self.note = ""
        self.color = CYAN
        self._shown = 0.0
        self._glide = QVariantAnimation(self)
        self._glide.setDuration(450)
        self._glide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._glide.valueChanged.connect(self._move_to)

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
        side = 60.0
        ring = QRectF((self.width() - side) / 2, 4, side, side)
        track = QColor("#ffffff")
        track.setAlpha(34)
        p.setPen(QPen(track, 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(ring, _START * 16, -_SWEEP * 16)
        if self.value is not None:
            p.setPen(QPen(QColor(self.color), 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(ring, _START * 16, -round(_SWEEP * 16 * min(100.0, max(0.5, self._shown)) / 100))
        font = QFont(self.font())
        font.setPixelSize(17)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(TEXT if self.value is not None else MUTED))
        p.drawText(ring, Qt.AlignmentFlag.AlignCenter, "–" if self.value is None else f"{self._shown:.0f}")
        font.setPixelSize(11)
        font.setBold(False)
        p.setFont(font)
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(0, 54, self.width(), 14), Qt.AlignmentFlag.AlignCenter, self.note)
        font.setPixelSize(12)
        p.setFont(font)
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(0, 72, self.width(), 18), Qt.AlignmentFlag.AlignCenter, self.label)


class SystemPanel(QWidget):
    def __init__(self, translate: Translate) -> None:
        super().__init__()
        self._t = translate
        self.dials = {name: Dial(translate(f"dial_{name}")) for name in ("cpu", "memory", "gpu", "vram", "disk")}
        row = QHBoxLayout()
        row.setSpacing(4)
        for dial in self.dials.values():
            row.addWidget(dial, 1)
        self.verdict = QLabel()
        self.busiest = QLabel()
        self.busiest.setObjectName("screenNote")
        for label in (self.verdict, self.busiest):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)  # program names are untrusted
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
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
            return _LEVEL_COLOR["bad" if "bad" in found else "warn"] if found else CYAN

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

    def _fit(self) -> None:
        """Take exactly the height the wrapped lines need; Qt's own guess lets them cover the dials."""
        self.layout().invalidate()
        self.setFixedHeight(self.layout().heightForWidth(self.width() if self.isVisible() else _WIDTH))
        self.layout().activate()

    def _list(self, names) -> str:
        # Each name keeps its own direction inside an Arabic line.
        return self._t("and").join(f"⁨{name}⁩" for name in names)

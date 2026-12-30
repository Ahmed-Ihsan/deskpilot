"""The window for children: white paper, blue ink, one thing to do at a time."""

from __future__ import annotations

import logging
import random
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from deskpilot.core.grammar import speak
from deskpilot.kids.course import LEVELS, Child, ChildStore, Course, Hint, Level, Mission
from deskpilot.kids.drawing import (
    BLUE,
    DEEP,
    GOLD,
    INK,
    LINE,
    SKY,
    SOFT,
    BlocksView,
    Confetti,
    Film,
    feather,
    gear,
    grid,
    paint_scene,
)
from deskpilot.platform.conda import load_kerberos
from deskpilot.ui.theme import DISPLAY_FAMILY, FONT_FAMILIES, load_fonts, use_accent
from deskpilot.ui.widgets import Act, Companion

log = logging.getLogger(__name__)
_HERE = Path(__file__).parent
SIZE = QSize(1040, 720)
#: How large words and blocks are for each age.
_BIG: dict[Level, float] = {"small": 1.28, "middle": 1.08, "big": 0.96}
_AGES: dict[Level, tuple[str, str]] = {"small": ("6 إلى 8", "صور وكلام كبير"), "middle": ("9 إلى 11", "مهمات أكبر"),
                                       "big": ("12 إلى 15", "شروط ومتغيرات")}
#: Keeps "!" and "؟" on the left end of a button's words.
_RTL = "\u200f"
_LADDER = {"question": "سؤال", "hint": "تلميح", "example": "مثال مشابه", "step": "الخطوة التالية"}


def picture(name: str, height: int, ratio: float = 2.0) -> QPixmap:
    """The emblem of the club, sharp at any size."""
    renderer = QSvgRenderer(str(_HERE / name))
    size = renderer.defaultSize()
    wide = round(height * size.width() / size.height())
    pixmap = QPixmap(round(wide * ratio), round(height * ratio))
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    renderer.render(p, QRectF(0, 0, pixmap.width(), pixmap.height()))
    p.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def style(big: float = 1.0) -> str:
    def px(size: float) -> str:
        return f"{round(size * big)}px"

    return f"""
QWidget {{ color: {INK}; font-family: {", ".join(f'"{f}"' for f in FONT_FAMILIES)}; font-size: 16px; }}
QLabel {{ background: transparent; }}
QLabel#brand {{ font-family: "{DISPLAY_FAMILY}"; font-size: 23px; font-weight: 700; color: {BLUE}; }}
QLabel#title {{ font-family: "{DISPLAY_FAMILY}"; font-size: 34px; font-weight: 700; color: {BLUE}; }}
QLabel#ask {{ font-family: "{DISPLAY_FAMILY}"; font-size: 20px; font-weight: 600; color: {INK}; }}
QLabel#sheet {{ font-family: "{DISPLAY_FAMILY}"; font-size: 28px; font-weight: 700; color: white; }}
QLabel#note {{ font-size: 14px; color: {SOFT}; }}
QLabel#noteWhite {{ font-size: 14px; color: {LINE}; }}
QLabel#talk {{ font-size: {px(18)}; font-weight: 600; }}
QLabel#idea {{ font-size: {px(15)}; color: {SOFT}; }}
QLabel#rung {{ font-family: "{DISPLAY_FAMILY}"; font-size: {px(16)}; font-weight: 700; color: {BLUE}; }}
QLabel#care {{ background: #fff8e1; border: 2px solid {GOLD}; border-radius: 14px; padding: 8px 14px; font-size: {px(14)}; }}
QLabel#code {{ background: {DEEP}; color: white; border-radius: 14px; padding: 12px 16px; font-family: "{QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()}"; font-size: 13px; }}
QLabel#count {{ font-family: "{DISPLAY_FAMILY}"; font-size: 22px; font-weight: 700; color: {BLUE}; }}
QPushButton {{ background: white; border: 2px solid {LINE}; border-radius: 18px; padding: 10px 22px; font-size: {px(17)}; font-weight: 600; }}
QPushButton:hover {{ border-color: {BLUE}; }}
QPushButton:focus {{ border-color: {GOLD}; }}
QPushButton[main="true"] {{ background: {BLUE}; border-color: {BLUE}; color: white; }}
QPushButton[main="true"]:hover {{ background: {DEEP}; }}
QPushButton[main="true"]:focus {{ border-color: {GOLD}; }}
QPushButton[main="true"]:disabled {{ background: {LINE}; border-color: {LINE}; }}
QPushButton[plain="true"] {{ background: transparent; border-color: transparent; color: {BLUE}; padding: 8px 12px; font-size: 16px; }}
QPushButton[plain="true"]:hover {{ background: {SKY}; }}
QPushButton[plain="true"]:focus {{ border-color: {GOLD}; }}
QPushButton[pick="true"]:checked {{ background: {SKY}; border: 3px solid {BLUE}; }}
"""


class Speaker:
    """Reads aloud with the voice of the computer, without the internet. Silent if it has none for Arabic."""

    def __init__(self) -> None:
        self._engine = None
        load_kerberos()
        try:
            from PySide6.QtCore import QLocale
            from PySide6.QtTextToSpeech import QTextToSpeech

            engine = QTextToSpeech()
            arabic = [place for place in engine.availableLocales() if place.language() == QLocale.Language.Arabic]
            if arabic:
                engine.setLocale(arabic[0])
                engine.setRate(-0.15)
                self._engine = engine
        except (ImportError, RuntimeError) as exc:
            log.info("no voice: %s", exc)

    @property
    def ready(self) -> bool:
        return self._engine is not None

    def say(self, text: str) -> None:
        if self._engine is not None:
            self._engine.stop()
            self._engine.say(text)

    def stop(self) -> None:
        if self._engine is not None:
            self._engine.stop()


# ---------------------------------------------------------------- pieces

class Paper(QWidget):
    """White drawing paper."""

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("white"))
        ink = QColor(LINE)
        ink.setAlphaF(0.5)
        grid(p, QRectF(self.rect()), ink)
        p.end()


class Bubble(QWidget):
    """What the companion says; the tip points at it."""

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(2, 2, -2, -20)
        path = QPainterPath()
        path.addRoundedRect(box, 22, 22)
        x = box.right() - 84
        tip = QPainterPath(QPointF(x - 20, box.bottom() - 2))
        tip.lineTo(x + 10, box.bottom() + 18)
        tip.lineTo(x + 14, box.bottom() - 2)
        tip.closeSubpath()
        p.setPen(QPen(QColor(BLUE), 2.5))
        p.setBrush(QColor("white"))
        p.drawPath(path.united(tip))
        p.end()


class Pick(QPushButton):
    """A large choice with a picture above its words."""

    def __init__(self, words: str, note: str, inside: QWidget) -> None:
        super().__init__()
        self.setProperty("pick", "true")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"{words}. {note}")
        column = QVBoxLayout(self)
        column.setContentsMargins(10, 8, 10, 10)
        column.setSpacing(0)
        head, small = QLabel(words), QLabel(note)
        head.setObjectName("ask")
        small.setObjectName("note")
        for piece in (inside, head, small):
            piece.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            column.addWidget(piece, 0, Qt.AlignmentFlag.AlignHCenter)


class Gears(QWidget):
    """One, two or three gears: the older, the more parts."""

    def __init__(self, count: int) -> None:
        super().__init__()
        self._count = count
        self.setFixedSize(120, 62)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        places = {1: ((60, 32, 24),), 2: ((42, 34, 23), (82, 26, 18)), 3: ((28, 36, 19), (62, 26, 19), (95, 36, 17))}
        for i, (x, y, r) in enumerate(places[self._count]):
            p.fillPath(gear(QPointF(x, y), r, 10, i * 0.314), QColor((BLUE, "#4c97ff", "#8fb4f5")[i]))
            p.setBrush(QColor("white"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(x, y), r * 0.36, r * 0.36)
        p.end()


def blueprint(p: QPainter, sheet: QWidget) -> None:
    box = QRectF(sheet.rect()).adjusted(1, 1, -1, -1)
    clip = QPainterPath()
    clip.addRoundedRect(box, 28, 28)
    p.setClipPath(clip)
    ink = QLinearGradient(0, 0, 0, box.height())
    ink.setColorAt(0, QColor(BLUE))
    ink.setColorAt(1, QColor(DEEP))
    p.fillRect(box, ink)
    lines = QColor("white")
    lines.setAlphaF(0.13)
    grid(p, box, lines)


class Card(QAbstractButton):
    """A course on the shelf, with a picture of what is made there."""

    def __init__(self, course: Course, parent: QWidget) -> None:
        super().__init__(parent)
        self.course, self.state, self.count, self.of = course, "locked", 0, 4
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_state(self, state: str, count: int, of: int) -> None:
        self.state, self.count, self.of = state, count, of
        self.setEnabled(state != "locked")
        words = {"done": "مكتمل", "now": "مسارك الآن", "locked": "مغلق"}[state]
        self.setAccessibleName(f"{self.course.title}. {words}. {count} من {of}")
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(5, 5, -5, -5)
        locked = self.state == "locked"
        if locked:
            p.setPen(QPen(QColor("#8ea6dc"), 2, Qt.PenStyle.DashLine))
            p.setBrush(QColor("#2247ac"))
        else:
            p.setPen(QPen(QColor(GOLD if self.hasFocus() else "white"), 5))
            p.setBrush(QColor("white"))
        p.drawRoundedRect(box, 22, 22)
        wide = box.width() - 24
        p.save()
        p.translate(box.left() + 12, box.top() + 14)
        p.setOpacity(0.35 if locked else 1)
        window = QPainterPath()
        window.addRoundedRect(QRectF(0, 0, wide, wide * 0.66), 14, 14)
        p.setClipPath(window)
        p.fillPath(window, QColor("white" if locked else SKY))
        p.setFont(self.font())
        paint_scene(p, self.course.cover, wide, wide * 0.66, 0.45)
        p.restore()
        font = QFont(DISPLAY_FAMILY)
        font.setPixelSize(23)
        font.setWeight(QFont.Weight.Bold)
        p.setFont(font)
        p.setPen(QColor("#a9bce8" if locked else BLUE))
        p.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        p.drawText(QRectF(box.left(), box.top() + wide * 0.66 + 22, box.width(), 40), Qt.AlignmentFlag.AlignCenter, self.course.title)
        step = 34
        for i in range(self.of):
            at = QPointF(box.center().x() + (self.of - 1) * step / 2 - i * step, box.bottom() - 28)
            if i < self.count:
                feather(p, at, 24)
            else:
                p.setPen(QPen(QColor("#8ea6dc" if locked else LINE), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(at, 9, 9)
        p.end()


class Shelf(QWidget):
    """All courses in their order; the helper stands on the one that is open."""

    def __init__(self) -> None:
        super().__init__()
        self.cards: list[Card] = []
        self.owl: Companion | None = None
        self.now = 0

    def arrange(self) -> None:
        gap = 18
        wide = (self.width() - 56 - gap * (len(self.cards) - 1)) // max(1, len(self.cards))
        high = round(wide * 0.66 + 128)
        top = round(max(150, (self.height() - high) / 2 + 40))
        for i, card in enumerate(self.cards):
            card.setGeometry(self.width() - 28 - wide - i * (wide + gap), top, wide, high)
        if self.owl is not None and self.cards:
            place = self.cards[self.now].geometry()
            self.owl.move(place.center().x() - self.owl.width() // 2, top - self.owl.height() + 10)
            self.owl.raise_()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        self.arrange()
        super().resizeEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        blueprint(p, self)
        p.end()


class Station(QAbstractButton):
    """A mission on the plan."""

    def __init__(self, number: int, title: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.number, self.title, self.state = number, title, "locked"
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(190, 158)

    def set_state(self, state: str) -> None:
        """"done", "now" or "locked"."""
        self.state = state
        self.setEnabled(state != "locked")
        words = {"done": "مكتملة", "now": "مهمتك الآن", "locked": "مغلقة"}[state]
        self.setAccessibleName(f"{self.number}. {self.title}. {words}")
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c, r = QPointF(self.width() / 2, 58), 46.0 if self.state == "now" else 40.0
        if self.state == "now" or self.hasFocus():
            ring = QColor(GOLD if self.hasFocus() else "white")
            ring.setAlphaF(1.0 if self.hasFocus() else 0.35)
            p.setPen(QPen(ring, 4))
            p.drawEllipse(c, r + 9, r + 9)
        shape = gear(c, r, 12)
        if self.state == "locked":
            p.setPen(QPen(QColor("#8ea6dc"), 2, Qt.PenStyle.DashLine))
            p.setBrush(QColor("#2247ac"))
            p.drawPath(shape)
        else:
            p.fillPath(shape, QColor("white"))
        font = QFont(DISPLAY_FAMILY)
        font.setPixelSize(32)
        font.setWeight(QFont.Weight.Bold)
        p.setFont(font)
        if self.state == "done":
            feather(p, c + QPointF(0, -1), 38)
        else:
            p.setPen(QColor(BLUE if self.state == "now" else "#8ea6dc"))
            p.drawText(QRectF(c.x() - 40, c.y() - 42, 80, 80), Qt.AlignmentFlag.AlignCenter, str(self.number))
        font.setPixelSize(20)
        p.setFont(font)
        p.setPen(QColor("white" if self.state != "locked" else "#a9bce8"))
        p.drawText(QRectF(0, 112, self.width(), 40), Qt.AlignmentFlag.AlignCenter, self.title + _RTL)
        p.end()


class Plan(QWidget):
    """The blueprint with the way from station to station."""

    #: from the right, as shares of the size
    PLACES = ((0.86, 0.33), (0.62, 0.66), (0.38, 0.33), (0.14, 0.66))

    def __init__(self) -> None:
        super().__init__()
        self.stations: list[Station] = []
        self.owl: Companion | None = None
        self.now = 0

    def place(self, i: int) -> QPointF:
        x, y = self.PLACES[i % len(self.PLACES)]
        return QPointF(self.width() * x, self.height() * y)

    def arrange(self) -> None:
        for i, station in enumerate(self.stations):
            station.move((self.place(i) - QPointF(station.width() / 2, 58)).toPoint())
        if self.owl is not None and self.stations:
            up = self.place(self.now).y() > self.height() / 2  # stands where the way leaves room
            y = self.place(self.now).y() + (-58 - self.owl.height() if up else 92)
            self.owl.move(QPoint(round(self.place(self.now).x() - self.owl.width() / 2), round(max(0, y))))
            self.owl.raise_()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        self.arrange()
        super().resizeEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        blueprint(p, self)
        way = QPainterPath(self.place(0))
        for i in range(1, len(self.stations)):
            a, b = self.place(i - 1), self.place(i)
            way.cubicTo(QPointF((a.x() + b.x()) / 2, a.y()), QPointF((a.x() + b.x()) / 2, b.y()), b)
        p.setPen(QPen(QColor("#8ea6dc"), 5, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap))
        p.drawPath(way)
        if self.now and len(self.stations) > 1:
            p.setPen(QPen(QColor("white"), 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            gone = QPainterPath(self.place(0))
            for i in range(1, self.now + 1):
                a, b = self.place(i - 1), self.place(i)
                gone.cubicTo(QPointF((a.x() + b.x()) / 2, a.y()), QPointF((a.x() + b.x()) / 2, b.y()), b)
            p.drawPath(gone)
        p.end()


# ---------------------------------------------------------------- the window

class KidsWindow(QWidget):
    def __init__(self, child: Child, courses: Sequence[Course], store: ChildStore | None = None, speaker: Speaker | None = None) -> None:
        super().__init__()
        self.child, self.courses, self._store = child, tuple(courses), store
        self.course = self._current_course()
        self._go_on: Callable[[], None] = self.ask_check
        self.speaker = speaker if speaker is not None else Speaker()
        self.mission: Mission | None = None
        self.shown_hints = 0
        load_fonts()
        self.setWindowTitle("المهندس الصغير")
        self.setWindowIcon(QIcon(picture("esc-icon-blue.svg", 128, 1.0)))
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setMinimumSize(900, 640)
        self.resize(SIZE)
        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._paper: QWidget | None = None
        self.confetti = Confetti(self)
        self._build("tracks" if child.level else "start")

    def say(self, text: str) -> str:
        return speak(text, self.child.address, self.child.voice)

    @property
    def level(self) -> Level:
        return self.child.level or "middle"

    @property
    def missions(self) -> list[Mission]:
        return self.course.levels[self.level]

    def _current_course(self) -> Course:
        return self.courses[self.child.open_courses(self.courses, self.level) - 1]

    # ------------------------------------------------------------ building

    def _build(self, page: str) -> None:
        """Everything in the size, colour and words that fit the child."""
        use_accent(self.child.companion)
        self.setStyleSheet(style(_BIG[self.level]))
        if self._paper is not None:
            self._outer.removeWidget(self._paper)
            self._paper.hide()
            self._paper.deleteLater()
        self._paper = Paper()
        self._outer.addWidget(self._paper)
        column = QVBoxLayout(self._paper)
        column.setContentsMargins(30, 16, 30, 22)
        column.setSpacing(12)
        column.addLayout(self._header())
        self.stack = QStackedWidget()
        self._pages = {"start": self._start_page(), "tracks": self._tracks_page(), "map": self._map_page(), "mission": self._mission_page()}
        for widget in self._pages.values():
            self.stack.addWidget(widget)
        column.addWidget(self.stack, 1)
        self._show(page)
        self._paper.show()

    @property
    def page(self) -> str:
        return next(name for name, widget in self._pages.items() if widget is self.stack.currentWidget())

    def _show(self, page: str) -> None:
        self.stack.setCurrentWidget(self._pages[page])
        self.back.setVisible(page in ("map", "mission"))
        self.back.setText("المسارات" if page == "map" else "الخريطة")
        self.change.setVisible(page == "tracks")
        self._count_box.setVisible(page != "start")
        self._count.setText(str(self.child.feathers))
        if page == "map":
            self._fill_map()
        if page == "tracks":
            self._fill_tracks()
        {"start": self.begin, "tracks": self.shelf.cards[self.shelf.now], "map": self.plan.stations[self.plan.now], "mission": self.done}[page].setFocus()

    def _header(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        emblem, brand = QLabel(), QLabel("المهندس الصغير")
        emblem.setPixmap(picture("esc-icon-blue.svg", 58))
        emblem.setAccessibleName("نادي المهندس العلمي")
        brand.setObjectName("brand")
        self.back = self._button("الخريطة", "plain", self._go_back)
        self.change = self._button("تغيير الرفيق والعمر", "plain", lambda: self._show("start"))
        self._count_box = QWidget()
        inside = QHBoxLayout(self._count_box)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.setSpacing(4)
        drawn = QPixmap(72, 80)
        drawn.fill(Qt.GlobalColor.transparent)
        p = QPainter(drawn)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        feather(p, QPointF(36, 40), 54)
        p.end()
        drawn.setDevicePixelRatio(2)
        sign = QLabel()
        sign.setPixmap(drawn)
        self._count = QLabel("0")
        self._count.setObjectName("count")
        inside.addWidget(sign)
        inside.addWidget(self._count)
        row.addWidget(emblem)
        row.addWidget(brand)
        row.addStretch(1)
        row.addWidget(self.change)
        row.addWidget(self.back)
        row.addWidget(self._count_box)
        return row

    def _button(self, words: str, kind: str, go: Callable[[], None]) -> QPushButton:
        button = QPushButton(words + _RTL)
        if kind:
            button.setProperty(kind, "true")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda: go())
        return button

    # ------------------------------------------------------------ the start

    def _start_page(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)
        column.addStretch(1)
        title = QLabel("أهلاً أيها المهندس الصغير!" if self.child.address == "m" else "أهلاً أيتها المهندسة الصغيرة!")
        title.setObjectName("title")
        title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        column.addWidget(title)
        halves = QHBoxLayout()
        halves.setSpacing(28)

        left = QVBoxLayout()
        left.addWidget(self._ask("من يساعدك؟"))
        owls = QHBoxLayout()
        owls.setSpacing(14)
        self.companions: dict[str, QPushButton] = {}
        self.owls: dict[str, Companion] = {}
        group = QButtonGroup(page)
        for name, words in (("luna", "لونا"), ("leo", "ليو")):
            use_accent(name)
            owl = Companion(who=name, outfit="engineer", side=176)
            pick = Pick(words, "", owl)
            pick.setMinimumHeight(236)
            pick.setChecked(self.child.companion == name)
            pick.clicked.connect(lambda _=False, chosen=name: self._choose(companion=chosen))
            group.addButton(pick)
            owls.addWidget(pick)
            self.companions[name], self.owls[name] = pick, owl
        use_accent(self.child.companion)
        left.addLayout(owls)
        left.addStretch(1)

        right = QVBoxLayout()
        right.addWidget(self._ask("كيف نناديك؟"))
        forms, form_group = QHBoxLayout(), QButtonGroup(page)
        forms.setSpacing(12)
        self.addresses: dict[str, QPushButton] = {}
        for form, words in (("f", "مهندسة"), ("m", "مهندس")):
            button = self._button(words, "pick", lambda chosen=form: self._choose(address=chosen))
            button.setCheckable(True)
            button.setChecked(self.child.address == form)
            button.setMinimumHeight(54)
            form_group.addButton(button)
            forms.addWidget(button)
            self.addresses[form] = button
        right.addLayout(forms)
        right.addSpacing(14)
        right.addWidget(self._ask("كم عمرك؟"))
        ages, age_group = QHBoxLayout(), QButtonGroup(page)
        ages.setSpacing(10)
        self.ages: dict[str, QPushButton] = {}
        for i, level in enumerate(LEVELS):
            pick = Pick(*_AGES[level], Gears(i + 1))
            pick.setMinimumHeight(144)
            pick.setChecked(self.child.level == level)
            pick.clicked.connect(lambda _=False, chosen=level: self._choose(level=chosen))
            age_group.addButton(pick)
            ages.addWidget(pick)
            self.ages[level] = pick
        right.addLayout(ages)
        right.addStretch(1)
        halves.addLayout(left, 1)
        halves.addLayout(right, 1)
        column.addLayout(halves)
        column.addSpacing(10)
        self.begin = self._button("هيا نبدأ", "main", self._begin)
        self.begin.setEnabled(self.child.level is not None)
        self.begin.setMinimumSize(240, 60)
        column.addWidget(self.begin, 0, Qt.AlignmentFlag.AlignHCenter)
        column.addStretch(1)
        return page

    @staticmethod
    def _ask(words: str) -> QLabel:
        label = QLabel(words)
        label.setObjectName("ask")
        return label

    def _choose(self, **choice: str) -> None:
        self.child = replace(self.child, **choice)  # type: ignore[arg-type]
        self._save()
        self._build("start")
        self.owls[self.child.companion].play(Act.WAVE if "companion" in choice else Act.HOP)

    def _begin(self) -> None:
        self._save()
        self.course = self._current_course()
        self._build("tracks")
        self.shelf.owl.play(Act.WAVE)

    def _save(self) -> None:
        if self._store is not None:
            self._store.save(self.child)

    # ------------------------------------------------------------ the courses

    def _tracks_page(self) -> QWidget:
        self.shelf = Shelf()
        inside = QVBoxLayout(self.shelf)
        inside.setContentsMargins(28, 18, 28, 16)
        title = QLabel(self.say("مسارات ⟨المهندسة|المهندس⟩"))
        title.setObjectName("sheet")
        inside.addWidget(title)
        inside.addStretch(1)
        for course in self.courses:
            card = Card(course, self.shelf)
            card.clicked.connect(lambda _=False, chosen=course: self.enter(chosen))
            self.shelf.cards.append(card)
        self.shelf.owl = Companion(self.shelf, who=self.child.companion, outfit="engineer", side=132)
        self.shelf.owl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        return self.shelf

    def _fill_tracks(self) -> None:
        reach = self.child.open_courses(self.courses, self.level)
        for i, card in enumerate(self.shelf.cards):
            missions = card.course.levels[self.level]
            count = sum(self.child.finished(self.level, mission) for mission in missions)
            card.set_state("done" if count == len(missions) else "now" if i < reach else "locked", count, len(missions))
        self.shelf.now = reach - 1
        self.shelf.arrange()

    def enter(self, course: Course) -> None:
        self.course = course
        self._build("map")
        self.plan.owl.play(Act.WAVE)

    def _go_back(self) -> None:
        if self.page == "mission":
            self._leave_mission()
        else:
            self._show("tracks")

    # ------------------------------------------------------------ the plan

    def _map_page(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        self.plan = Plan()
        inside = QVBoxLayout(self.plan)
        inside.setContentsMargins(28, 18, 28, 16)
        self._map_title = QLabel()
        self._map_title.setObjectName("sheet")
        inside.addWidget(self._map_title)
        inside.addStretch(1)
        note = QLabel("  ".join(filter(None, ["مهمات تجريبية، بانتظار مراجعة المدرب." if self.course.draft else "", self.course.note])))
        note.setObjectName("noteWhite")
        inside.addWidget(note)
        for i, mission in enumerate(self.missions):
            station = Station(i + 1, mission.title, self.plan)
            station.clicked.connect(lambda _=False, chosen=mission: self.open(chosen))
            self.plan.stations.append(station)
        self.plan.owl = Companion(self.plan, who=self.child.companion, outfit="engineer", side=132)
        self.plan.owl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        column.addWidget(self.plan)
        return page

    def _fill_map(self) -> None:
        reach = self.child.open_missions(self.missions, self.level)
        all_done = self.child.finished_course(self.level, self.course)
        self._map_title.setText(self.say(f"⟨أحسنتِ، أكملتِ|أحسنت، أكملت⟩ مخطط {self.course.title} كله!") if all_done else f"مخطط {self.course.title}")
        for i, (station, mission) in enumerate(zip(self.plan.stations, self.missions, strict=True)):
            done = self.child.finished(self.level, mission)
            station.set_state("done" if done else "now" if i < reach else "locked")
        self.plan.now = reach - 1
        self.plan.arrange()
        self.plan.update()

    # ------------------------------------------------------------ a mission

    def _mission_page(self) -> QWidget:
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(26)
        talk = QVBoxLayout()
        talk.setSpacing(4)
        self._title = QLabel()
        self._title.setObjectName("title")
        self.bubble = Bubble()
        words = QVBoxLayout(self.bubble)
        words.setContentsMargins(24, 16, 24, 36)
        words.setSpacing(6)
        self._rung, self._talk, self._idea = QLabel(), QLabel(), QLabel()
        for label, name in ((self._rung, "rung"), (self._talk, "talk"), (self._idea, "idea")):
            label.setObjectName(name)
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            words.addWidget(label)
        self.options: list[QPushButton] = []  # as in the mission; shown in another order
        self._option_box = QVBoxLayout()
        self._option_box.setSpacing(8)
        words.addLayout(self._option_box)
        self.owl = Companion(who=self.child.companion, outfit="engineer", side=round(150 * min(1.15, _BIG[self.level])))
        below = QHBoxLayout()
        below.addWidget(self.owl)
        buttons = QVBoxLayout()
        buttons.setSpacing(10)
        self.help = self._button(self.say("⟪ساعديني|ساعدني⟫"), "", self.next_hint)
        self.done = self._button("أكملتها!", "main", lambda: self._go_on())
        self.listen = self._button("اسمع", "plain", self._read_aloud)
        for button in (self.help, self.done):
            button.setMinimumHeight(round(50 * _BIG[self.level]))
            buttons.addWidget(button)
        buttons.addWidget(self.listen)
        below.addLayout(buttons, 1)
        talk.addWidget(self._title)
        talk.addWidget(self.bubble)
        talk.addLayout(below)
        self.care = QLabel()
        self.care.setObjectName("care")
        self.care.setWordWrap(True)
        talk.addSpacing(6)
        talk.addWidget(self.care)
        talk.addStretch(1)

        sight = QVBoxLayout()
        sight.setSpacing(10)
        self._caption = caption = QLabel("هكذا تبدو النتيجة. رسم مبسّط، وليس مخطط توصيل." if self.course.id == "arduino" else "هكذا تبدو النتيجة")
        caption.setObjectName("note")
        self.film = Film()
        self.film.setMinimumHeight(250)
        self._blocks_name = QLabel()
        self._blocks_name.setObjectName("rung")
        self.blocks = BlocksView()
        self.code = QLabel()
        self.code.setObjectName("code")
        self.code.setTextFormat(Qt.TextFormat.PlainText)
        self.code.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.code.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.sketch = Film()
        self.sketch.setFixedHeight(220)
        self._blocks_box = QWidget()
        inside = QVBoxLayout(self._blocks_box)
        inside.setContentsMargins(0, 4, 0, 0)
        inside.addWidget(self._blocks_name)
        for view in (self.blocks, self.code, self.sketch):
            inside.addWidget(view)
        inside.addStretch(1)
        sight.addWidget(caption)
        sight.addWidget(self.film)
        sight.addWidget(self._blocks_box)
        sight.addStretch(1)
        row.addLayout(talk, 11)
        row.addLayout(sight, 10)
        return page

    def open(self, mission: Mission) -> None:
        self.mission, self.shown_hints = mission, 0
        self._title.setText(mission.title)
        self._ask_nothing()
        self._show_hint(None)
        self.care.setText("السلامة: " + mission.care)
        self.care.setVisible(bool(mission.care))
        if mission.kit or mission.care or mission.adult:
            self._prepare(mission)
        else:
            self._tell("", mission.goal, mission.idea)
        self.film.play(mission.scene)
        self._show("mission")
        self.owl.play(Act.WAVE)
        if self.level == "small":
            self._read_aloud()

    def _prepare(self, mission: Mission) -> None:
        """What is needed and what is dangerous comes before the goal; some things wait for a grown-up."""
        self._tell("قبل أن نبدأ", "نحتاج: " + "، ".join(mission.kit) + "." if mission.kit else "نحضّر المكان أولاً.")
        self.help.hide()
        self.done.setText(("معي شخص كبير، هيا" if mission.adult else "كل شيء جاهز") + _RTL)
        self._go_on = self._start_mission

    def _start_mission(self) -> None:
        assert self.mission is not None
        self._ask_nothing()
        self._tell("", self.mission.goal, self.mission.idea)
        self.owl.play(Act.HAPPY)
        if self.level == "small":
            self._read_aloud()

    def _leave_mission(self) -> None:
        self.speaker.stop()
        self._show("map")

    def _tell(self, rung: str, words: str, idea: str = "") -> None:
        self._rung.setText(rung)
        self._rung.setVisible(bool(rung))
        self._talk.setText(self.say(words))
        self._idea.setText(self.say(idea))
        self._idea.setVisible(bool(idea))
        self.listen.setVisible(self.speaker.ready)

    def _read_aloud(self) -> None:
        care = self.care.text() if self._go_on == self._start_mission else ""
        self.speaker.say(". ".join(filter(None, [self._talk.text(), care, *self._shown_options()])))

    def _shown_options(self) -> list[str]:
        """The answers from top to bottom."""
        return [self._option_box.itemAt(i).widget().text() for i in range(self._option_box.count())]

    def _show_hint(self, hint: Hint | None) -> None:
        long = hint is not None and hint.code.count("\n") > 12  # a program needs the whole column
        self.film.setVisible(not long)
        self._caption.setVisible(not long)
        self._blocks_box.setVisible(hint is not None)
        if hint is None:
            return
        self._blocks_name.setText(_LADDER[hint.kind])
        self.blocks.setVisible(bool(hint.blocks))
        self.code.setVisible(bool(hint.code))
        self.sketch.setVisible(bool(hint.scene))
        if hint.blocks:
            self.blocks.show_blocks(hint.blocks, _BIG[self.level])
        self.code.setText(hint.code)
        if hint.scene:
            self.sketch.play(hint.scene)

    def next_hint(self) -> None:
        """One rung further: a question, a nudge, an example, the next step. Never the solution."""
        assert self.mission is not None
        hints = self.mission.hints
        if self.shown_hints >= len(hints):
            self._tell("المدرب", "هذا كل ما عندي. ⟨ارفعي يدكِ واسألي|ارفع يدك واسأل⟩ المدرب، فالمهندسون يسألون بعضهم.")
            self.owl.play(Act.LOVE)
            return
        hint = hints[self.shown_hints]
        self.shown_hints += 1
        self._tell(f"{_LADDER[hint.kind]} ({self.shown_hints} من {len(hints)})", hint.text)
        if hint.blocks or hint.code or hint.scene:
            self._show_hint(hint)
        self.help.setText(self.say("⟪ساعديني|ساعدني⟫ أكثر") + _RTL)
        self.owl.play(Act.TILT if hint.kind == "question" else Act.PROUD)
        if self.level == "small":
            self._read_aloud()

    # ------------------------------------------------------------ finished

    def _ask_nothing(self) -> None:
        for button in self.options:
            self._option_box.removeWidget(button)
            button.hide()
            button.deleteLater()
        self.options = []
        self.help.setText(self.say("⟪ساعديني|ساعدني⟫"))
        self.help.show()
        self.done.setText("أكملتها!" + _RTL)
        self.done.show()
        self._go_on = self.ask_check

    def ask_check(self) -> None:
        """A small question about what the child just made."""
        assert self.mission is not None
        check = self.mission.check
        self._ask_nothing()
        self._tell("سؤال أخير", check.question)
        self.help.hide()
        self.done.hide()
        self.care.hide()
        self.options = [self._button(self.say(words), "", lambda chosen=i: self.answer(chosen)) for i, words in enumerate(check.options)]
        for button in random.sample(self.options, len(self.options)):  # the place says nothing about the answer
            self._option_box.addWidget(button)
        self.owl.play(Act.TILT)
        if self.level == "small":
            self._read_aloud()

    def answer(self, chosen: int) -> None:
        assert self.mission is not None
        check = self.mission.check
        if chosen != check.right:
            self.options[chosen].setEnabled(False)
            self._tell("قريب!", "⟨فكّري|فكّر⟩ مرة أخرى، و⟨انظري|انظر⟩ إلى النتيجة جيداً. " + check.question)
            self.owl.play(Act.LOVE)
            return
        new = not self.child.finished(self.level, self.mission)
        self.child = self.child.finish(self.level, self.mission)
        self._save()
        self._ask_nothing()
        self._tell(self.say("⟨أحسنتِ|أحسنت⟩! ريشة جديدة" if new else "⟨أحسنتِ|أحسنت⟩!"), check.why,
                   ("تحدٍّ إضافي: " + self.mission.extra) if self.mission.extra else "")
        self._count.setText(str(self.child.feathers))
        self.help.hide()
        self.done.setText("إلى الخريطة")
        self._go_on = self._after_success
        self._show_hint(None)
        self.owl.play(Act.HAPPY)
        self.confetti.burst()
        QTimer.singleShot(1500, lambda: self.owl.play(Act.HOP) if self.page == "mission" else None)
        if self.level == "small":
            self._read_aloud()

    def _after_success(self) -> None:
        self._leave_mission()
        self.plan.owl.play(Act.HOP)
        if self.child.finished_course(self.level, self.course):
            self.confetti.burst()

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Close:
            self.speaker.stop()
        return super().event(event)


def child_store() -> ChildStore:
    """Where the choices of the child are kept. The first time they are those made in DeskPilot itself."""
    from deskpilot.config import state_dir
    from deskpilot.profile import ProfileStore

    known = ProfileStore(state_dir() / "profile.json").load()
    return ChildStore(state_dir() / "little-engineer.json", Child(known.companion, known.address))


def run_kids() -> int:
    """``deskpilot kids``: only the missions; no model, screen or microphone is used."""
    from PySide6.QtWidgets import QApplication

    from deskpilot.kids.course import load_courses

    app = QApplication.instance() or QApplication([])
    store = child_store()
    window = KidsWindow(store.load(), load_courses(), store)
    window.show()
    return app.exec()

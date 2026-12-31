"""Colours, stylesheet and icons of the popup.

The colours keep the meaning they have on aircraft displays: cyan is what the user set, green is
what is running, amber wants attention, red stops. Everything else is the night over a desert: see
``widgets/sky.py``.
"""

from __future__ import annotations

import logging
import re
from functools import cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

log = logging.getLogger(__name__)

#: The sky from top to horizon, and the sand in front of it and further away.
NIGHT, SKY, DUSK = "#121a3d", "#232a5a", "#5a3f6e"
SAND, SAND_FAR = "#241c3c", "#33264d"
#: The lightest tone behind text, and the ink on bright buttons.
SLATE = SKY
INK = "#1c1530"
TEXT = "#f4f2fb"
MUTED = "#c3c4de"
#: Quieter than TEXT, for quotes and sources: they can stand on the pink of the horizon.
SOFT = "#e0dff0"
#: What the user set, and the companion at rest: Luna's pink or Leo's blue. See ``accent``.
CYAN = "#f7a8d8"
_ACCENTS = {"luna": (CYAN, "#fcc9e6"), "leo": ("#8fdcf0", "#b9eaf7")}
_accent = "luna"
GREEN = "#86dfab"
AMBER = "#f6c263"
RED = "#ff8b78"

FONT_FAMILIES = ["IBM Plex Sans Arabic", "Adwaita Sans", "Noto Sans Arabic UI", "Noto Sans Arabic", "Cantarell", "sans-serif"]
MONO_FAMILIES = ["Adwaita Mono", "Noto Sans Mono", "monospace"]
#: For titles and the state: the hand of a storybook, and still easy to read.
DISPLAY_FAMILY = "El Messiri"
MIN_OPACITY, MAX_OPACITY = 0.6, 1.0
#: Percent: how small and how large the text of the popup can be made, and one step.
MIN_TEXT, USUAL_TEXT, MAX_TEXT, TEXT_STEP = 80, 100, 200, 10
_text = USUAL_TEXT
_PIXELS = re.compile(r"(border-radius: )?\b(\d+)px")


def use_accent(companion: str) -> None:
    """Widgets built from now on have the colour of ``companion``."""
    global _accent
    _accent = companion if companion in _ACCENTS else "luna"


def accent() -> str:
    return _ACCENTS[_accent][0]


def link_color() -> str:
    """The lighter tone of the companion: it has to be read as text, also above the pink horizon."""
    return _ACCENTS[_accent][1]


def use_text_size(percent: int) -> None:
    """What is drawn from now on has this size; the popup tells its widgets when it changes."""
    global _text
    _text = percent


def text_size() -> int:
    """In percent of the usual size."""
    return _text


def px(pixels: float) -> int:
    """``pixels`` of the usual size in the size the user chose. Ask when drawing, never keep the answer."""
    return round(pixels * _text / 100)


@cache
def load_fonts() -> None:
    """Make the fonts that come with DeskPilot known to Qt; without them the system's are used."""
    for path in sorted((Path(__file__).parent / "fonts").glob("*.ttf")):
        if QFontDatabase.addApplicationFont(str(path)) < 0:
            log.warning("could not load the font %s", path.name)


def clamp_opacity(opacity: float) -> float:
    """Below 0.6 the text is no longer readable over a white window."""
    return max(MIN_OPACITY, min(MAX_OPACITY, opacity))


def _rgba(color: str, alpha: float) -> str:
    red, green, blue = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    return f"rgba({red}, {green}, {blue}, {round(alpha * 255)})"


def stylesheet(text: int = USUAL_TEXT) -> str:
    """The style of a window whose text has ``text`` percent of the usual size."""

    def resized(found: re.Match) -> str:
        radius, pixels = found[1] or "", int(found[2])
        if pixels <= 2:  # thin lines stay thin
            return found[0]
        # A radius that is more than half of the side is ignored by Qt, so it is never rounded up.
        return f"{radius}{pixels * text // 100 if radius else round(pixels * text / 100)}px"

    return _PIXELS.sub(resized, _usual_stylesheet())


def _usual_stylesheet() -> str:
    hover = _rgba("#ffffff", 0.16)
    edge = _rgba("#ffffff", 0.18)
    menu = "#262c5c"
    color, light = _ACCENTS[_accent]
    # Named here, because a style sheet keeps the font of the window from reaching its children.
    families = ", ".join(f'"{name}"' for name in FONT_FAMILIES)
    return f"""
* {{ font-family: {families}; font-size: 13px; color: {TEXT}; }}
QLabel {{ background: transparent; }}
QLabel#status {{ font-family: "{DISPLAY_FAMILY}"; font-size: 17px; font-weight: 600; }}
QLabel#startTitle {{ font-family: "{DISPLAY_FAMILY}"; font-size: 23px; font-weight: 500; }}
QWidget#panel {{ background: {_rgba("#0d0e28", 0.42)}; border: 1px solid {_rgba("#ffffff", 0.09)}; border-radius: 14px; }}
QLabel#verdict {{ font-size: 14px; font-weight: 600; }}
QLabel#screenTitle {{ color: {TEXT}; font-weight: 600; }}
QLabel#screenNote {{ color: {MUTED}; font-size: 12px; }}

QTextBrowser {{ background: transparent; border: none; font-size: 15px; selection-background-color: #4a5aa8; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {hover}; border-radius: 4px; min-height: 28px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}

QFrame#composer {{ background: {_rgba("#3d3163", 0.94)}; border: 1px solid {_rgba("#ffffff", 0.10)}; border-radius: 16px; }}
QFrame#composer[active="true"] {{ border-color: {_rgba(color, 0.7)}; }}
QLineEdit {{ background: transparent; border: none; font-size: 15px; padding: 4px 2px; selection-background-color: #4a5aa8; }}

QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 9px; padding: 5px 10px; icon-size: 16px; }}
QPushButton:hover {{ background: {hover}; }}
QPushButton:focus {{ border-color: {_rgba(color, 0.8)}; }}
QPushButton:disabled {{ color: {_rgba(TEXT, 0.4)}; }}
QPushButton::menu-indicator {{ image: none; width: 0; }}
QPushButton[compact="true"] {{ icon-size: 20px; padding: 0; min-width: 32px; max-width: 32px; min-height: 32px; max-height: 32px; }}
QPushButton[header="true"] {{ min-width: 26px; max-width: 26px; }}
QPushButton[chip="true"] {{ color: {MUTED}; padding: 4px 8px; }}
QPushButton[chip="true"]:checked {{ color: {GREEN}; background: {_rgba(GREEN, 0.14)}; }}
QPushButton[choice="true"] {{ background: {_rgba("#ffffff", 0.11)}; border-color: {edge}; border-radius: 17px; padding: 7px 13px; icon-size: 18px; }}
QPushButton[choice="true"]:hover {{ background: {_rgba("#ffffff", 0.20)}; }}
QPushButton[choice="true"]:focus {{ border-color: {color}; }}
QPushButton[outside="true"] {{ color: {AMBER}; }}
QPushButton#send {{ background: {color}; border-radius: 16px; }}
QPushButton#send:hover {{ background: {light}; }}
QPushButton[primary="true"] {{ background: {color}; color: {INK}; font-size: 15px; font-weight: 600; border-radius: 12px; padding: 10px 26px; }}
QPushButton[primary="true"]:hover {{ background: {light}; }}
QPushButton[primary="true"]:disabled {{ background: {_rgba(color, 0.3)}; color: {_rgba(INK, 0.7)}; }}
QPushButton[primary="true"]:focus {{ border: 2px solid #ffffff; }}
QPushButton[quiet="true"] {{ color: {MUTED}; padding: 9px 14px; }}
QPushButton[tile="true"] {{ background: {_rgba("#0d0e28", 0.40)}; border: 1px solid {_rgba("#ffffff", 0.10)}; border-radius: 16px; }}
QPushButton[tile="true"]:hover {{ background: {_rgba("#0d0e28", 0.58)}; }}
QPushButton[tile="true"]:checked {{ background: {_rgba(color, 0.16)}; border: 2px solid {color}; }}
QPushButton[tile="true"]:focus {{ border-color: {light}; }}
QPushButton[segment="true"] {{ background: {_rgba("#0d0e28", 0.40)}; border-color: {_rgba("#ffffff", 0.10)}; border-radius: 12px; padding: 7px 20px; font-size: 15px; }}
QPushButton[segment="true"]:checked {{ background: {_rgba(color, 0.20)}; border-color: {color}; }}
QLabel#pageTitle {{ font-family: "{DISPLAY_FAMILY}"; font-size: 27px; font-weight: 600; }}
QLabel#tileTitle {{ font-family: "{DISPLAY_FAMILY}"; font-size: 18px; font-weight: 600; }}
QLabel#body {{ color: {MUTED}; font-size: 14px; }}
QLabel#alarm {{ color: {RED}; font-size: 14px; }}
QLineEdit#field {{ background: {_rgba("#0d0e28", 0.45)}; border: 1px solid {_rgba("#ffffff", 0.16)}; border-radius: 12px; padding: 9px 13px; }}
QLineEdit#field:focus {{ border-color: {color}; }}
QProgressBar {{ background: {_rgba("#0d0e28", 0.5)}; border: none; border-radius: 5px; max-height: 10px; min-height: 10px; }}
QProgressBar::chunk {{ background: {color}; border-radius: 5px; }}
QPushButton#stop {{ background: {_rgba(RED, 0.24)}; border-radius: 16px; }}
QPushButton#mic:pressed, QPushButton#mic[live="true"] {{ background: {GREEN}; border-radius: 16px; }}

QFrame#preview {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #fbd285, stop:1 #f0ac52); border: none; border-radius: 16px; }}
QFrame#preview QLabel, QFrame#preview QCheckBox {{ color: {INK}; }}
QLabel#previewThought {{ font-family: "{DISPLAY_FAMILY}"; font-size: 18px; font-weight: 600; }}
QLabel#previewAction {{ font-weight: 600; font-size: 14px; }}
QPlainTextEdit#previewText {{ color: {INK}; background: {_rgba("#ffffff", 0.42)}; border: none; border-radius: 8px;
    selection-background-color: {INK}; selection-color: {AMBER}; }}
QFrame#preview QScrollBar::handle:vertical {{ background: {_rgba(INK, 0.4)}; }}
QPushButton#approve {{ background: {INK}; color: {AMBER}; font-weight: 600; padding: 9px 22px; border-radius: 10px; }}
QPushButton#approve:hover {{ background: #33264d; }}
QPushButton#reject {{ background: transparent; color: {INK}; border-color: {_rgba(INK, 0.55)}; padding: 9px 18px; border-radius: 10px; }}
QPushButton#reject:hover {{ background: {_rgba(INK, 0.12)}; }}
QPushButton#approve:focus, QPushButton#reject:focus {{ border: 2px solid #ffffff; }}
QPushButton#approve:disabled {{ background: {_rgba(INK, 0.25)}; color: {_rgba(INK, 0.6)}; }}
QPushButton#reject:disabled {{ color: {_rgba(INK, 0.5)}; border-color: {_rgba(INK, 0.25)}; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {MUTED}; border-radius: 5px; background: transparent; }}
QCheckBox::indicator:checked {{ background: {AMBER}; border-color: {AMBER}; }}
QFrame#preview QCheckBox::indicator {{ border-color: {INK}; }}
QFrame#preview QCheckBox::indicator:checked {{ background: {INK}; }}
QCheckBox:focus {{ color: {color}; }}
QFrame#preview QCheckBox:focus {{ text-decoration: underline; }}

QMenu {{ background: {menu}; border: 1px solid {edge}; border-radius: 10px; padding: 6px; icon-size: 16px; }}
QMenu::item {{ padding: 7px 24px; border-radius: 7px; }}
QMenu::item:selected {{ background: {hover}; }}
QMenu::item:checked {{ color: {color}; }}
QMenu::separator {{ height: 1px; background: {edge}; margin: 5px 8px; }}
QToolTip {{ background: {menu}; color: {TEXT}; border: 1px solid {edge}; padding: 4px 6px; }}
"""


#: 24x24 stroke drawings.
_ICONS = {
    "mic": '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3"/>',
    "send": '<path d="M12 19V5M6 11l6-6 6 6"/>',
    "stop": '<rect x="7" y="7" width="10" height="10" rx="2" fill="{color}"/>',
    "new": '<path d="M12 5v14M5 12h14"/>',
    "memory": '<path d="M7 4h10a1 1 0 0 1 1 1v15l-6-4-6 4V5a1 1 0 0 1 1-1z"/>',
    "memory-off": '<path d="M8.5 4H17a1 1 0 0 1 1 1v10M18 20l-6-4-6 4V7M4 4l16 16"/>',
    "eye": '<path d="M2.500 12S6 5.500 12 5.500 21.500 12 21.500 12 18 18.500 12 18.500 2.500 12 2.500 12z"/>'
           '<circle cx="12" cy="12" r="3"/>',
    "eye-off": '<path d="M9.500 5.900A8.500 8.500 0 0 1 12 5.500c6 0 9.500 6.500 9.500 6.500a17 17 0 0 1-2.600 3.400'
               'M6.300 7.400A16.500 16.500 0 0 0 2.500 12S6 18.500 12 18.500a9 9 0 0 0 4.700-1.400M4 4l16 16"/>',
    "power": '<path d="M12 4v7.500M7.500 7a7 7 0 1 0 9 0"/>',
    "hide": '<path d="M6 12h12"/>',
    "folder": '<path d="M4 7a1.5 1.5 0 0 1 1.5-1.5h4l2 2.5h7A1.5 1.5 0 0 1 20 9.500v8A1.500 1.500 0 0 1 18.500 19h-13'
              'A1.500 1.500 0 0 1 4 17.500z"/>',
    "pointer": '<path d="M6 4l12 7-5.200 1.500L10.500 18z"/>',
    "gauge": '<path d="M5.500 18a8.500 8.500 0 1 1 13 0M12 13.500l3.500-4.500"/>',
    "web": '<circle cx="12" cy="12" r="8.500"/><path d="M3.500 12h17M12 3.500c3 2.500 3.800 5.500 3.800 8.500S15 18 12 20.500'
           'M12 3.500C9 6 8.200 9 8.200 12S9 18 12 20.500"/>',
    "document": '<path d="M7 3.500h7l4 4V20a.500.500 0 0 1-.500.500h-10.500A.500.500 0 0 1 6.500 20V4A.500.500 0 0 1 7 3.500z"/>'
                '<path d="M9.500 12h5.500M9.500 15.500h5.500"/>',
    "screen": '<rect x="3.5" y="5" width="17" height="11.500" rx="2"/><path d="M9 20h6M12 16.500V20"/>',
    "close": '<path d="M8 8l8 8M16 8l-8 8"/>',
    "spark": '<path d="M12 4l1.800 5.200L19 11l-5.200 1.800L12 18l-1.800-5.200L5 11l5.200-1.800zM18.500 16.500v3M17 18h3"/>',
    "settings": '<path d="M5 8h8M17 8h2M5 16h2M11 16h8"/><circle cx="15" cy="8" r="2"/><circle cx="9" cy="16" r="2"/>',
    "teach": '<path d="M12 5L3 9l9 4 9-4zM7 11v4.500c3 2.300 7 2.300 10 0V11M21 9v5"/>',
    "lecture": '<rect x="4" y="4.500" width="16" height="11" rx="1.500"/><path d="M8 8.500h8M8 11.500h5M12 15.500V19M9 19.500h6"/>',
    "translate": '<path d="M4 6h8M8 4v2M10.500 6c-.800 3.500-3 6-6 7.500M6 9c1.200 2 2.800 3.500 5 4.500M12.500 20l4-10 4 10M14 17h5"/>',
    "simplify": '<path d="M5 6h14M5 11h9M5 16h5M16 13v6M13.500 16.500L16 19l2.500-2.500"/>',
    "check": '<path d="M5 12.500l4.500 4.500L19 7.500"/>',
    "pen": '<path d="M4.500 19.500l1-4L16 5l3 3L8.500 18.500zM14 7l3 3"/>',
    "reply": '<path d="M10 6l-6 5.500 6 5.500v-3.500c5 0 8 1.200 10 4-.500-5-3.500-8-10-8.300z"/>',
    "shield": '<path d="M12 4l7 2.500V12c0 4-3 6.800-7 8-4-1.200-7-4-7-8V6.500zM12 9v3.500M12 15.500v.100"/>',
    "bug": '<circle cx="12" cy="12" r="8"/><path d="M12 8v4.500M12 15.800v.100"/>',
    "code": '<path d="M8.500 7.500L4 12l4.500 4.500M15.500 7.500L20 12l-4.500 4.500M13.500 5l-3 14"/>',
    "lock": '<rect x="5.500" y="11" width="13" height="8.500" rx="2"/><path d="M8.500 11V8a3.500 3.500 0 0 1 7 0v3"/>',
    "table": '<rect x="4" y="5" width="16" height="14" rx="1.500"/><path d="M4 10h16M4 14.500h16M10 5v14"/>',
    "copy": '<rect x="8.500" y="8.500" width="11" height="11" rx="2"/><path d="M15.500 8.500V6a1.500 1.500 0 0 0-1.500-1.500H6A1.500 1.500 0 0 0 4.500 6v8A1.500 1.500 0 0 0 6 15.500h2.500"/>',
    "down": '<path d="M8 10l4 4 4-4"/>',
}


def icon(name: str, color: str = TEXT, size: int = 20) -> QIcon:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
           f'{_ICONS[name].replace("{color}", color)}</svg>')
    drawing, made = QSvgRenderer(QByteArray(svg.encode())), QIcon()
    for side in (size, size * MAX_TEXT // USUAL_TEXT):  # Qt makes a picture smaller, but never larger
        pixmap = QPixmap(QSize(side * 2, side * 2))
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        drawing.render(painter)
        painter.end()
        pixmap.setDevicePixelRatio(2)
        made.addPixmap(pixmap)
    return made

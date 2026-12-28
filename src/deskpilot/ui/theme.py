"""Colours, stylesheet and icons of the popup.

The colours keep the meaning they have on aircraft displays: cyan is what the user set, green is
what is running, amber wants attention, red stops. Everything else is the night over a desert: see
``widgets/sky.py``.
"""

from __future__ import annotations

import logging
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
#: Luna's pink; the name is kept so that changes of the shared project still fit.
CYAN = "#f7a8d8"
GREEN = "#86dfab"
AMBER = "#f6c263"
RED = "#ff8b78"

FONT_FAMILIES = ["IBM Plex Sans Arabic", "Adwaita Sans", "Noto Sans Arabic UI", "Noto Sans Arabic", "Cantarell", "sans-serif"]
MONO_FAMILIES = ["Adwaita Mono", "Noto Sans Mono", "monospace"]
#: For titles and the state: the hand of a storybook, and still easy to read.
DISPLAY_FAMILY = "El Messiri"
MIN_OPACITY, MAX_OPACITY = 0.6, 1.0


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


def stylesheet() -> str:
    hover = _rgba("#ffffff", 0.16)
    edge = _rgba("#ffffff", 0.18)
    menu = "#262c5c"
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
QFrame#composer[active="true"] {{ border-color: {_rgba(CYAN, 0.7)}; }}
QLineEdit {{ background: transparent; border: none; font-size: 15px; padding: 4px 2px; selection-background-color: #4a5aa8; }}

QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 9px; padding: 5px 10px; }}
QPushButton:hover {{ background: {hover}; }}
QPushButton:focus {{ border-color: {_rgba(CYAN, 0.8)}; }}
QPushButton:disabled {{ color: {_rgba(TEXT, 0.4)}; }}
QPushButton::menu-indicator {{ image: none; width: 0; }}
QPushButton[compact="true"] {{ padding: 0; min-width: 32px; max-width: 32px; min-height: 32px; max-height: 32px; }}
QPushButton[chip="true"] {{ color: {MUTED}; padding: 4px 8px; }}
QPushButton[chip="true"]:checked {{ color: {GREEN}; background: {_rgba(GREEN, 0.14)}; }}
QPushButton[choice="true"] {{ background: {_rgba("#ffffff", 0.11)}; border-color: {edge}; border-radius: 17px; padding: 7px 13px; }}
QPushButton[choice="true"]:hover {{ background: {_rgba("#ffffff", 0.20)}; }}
QPushButton[choice="true"]:focus {{ border-color: {CYAN}; }}
QPushButton[outside="true"] {{ color: {AMBER}; }}
QPushButton#send {{ background: {CYAN}; border-radius: 16px; }}
QPushButton#send:hover {{ background: #fcc9e6; }}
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
QCheckBox:focus {{ color: {CYAN}; }}
QFrame#preview QCheckBox:focus {{ text-decoration: underline; }}

QMenu {{ background: {menu}; border: 1px solid {edge}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 14px; border-radius: 7px; }}
QMenu::item:selected {{ background: {hover}; }}
QMenu::item:checked {{ color: {CYAN}; }}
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
    "hide": '<path d="M6 12h12"/>',
    "folder": '<path d="M4 7a1.5 1.5 0 0 1 1.5-1.5h4l2 2.5h7A1.5 1.5 0 0 1 20 9.500v8A1.500 1.500 0 0 1 18.500 19h-13'
              'A1.500 1.500 0 0 1 4 17.500z"/>',
    "pointer": '<path d="M6 4l12 7-5.200 1.500L10.500 18z"/>',
    "gauge": '<path d="M5.500 18a8.500 8.500 0 1 1 13 0M12 13.500l3.500-4.500"/>',
    "document": '<path d="M7 3.500h7l4 4V20a.500.500 0 0 1-.500.500h-10.500A.500.500 0 0 1 6.500 20V4A.500.500 0 0 1 7 3.500z"/>'
                '<path d="M9.500 12h5.500M9.500 15.500h5.500"/>',
    "screen": '<rect x="3.5" y="5" width="17" height="11.500" rx="2"/><path d="M9 20h6M12 16.500V20"/>',
    "close": '<path d="M8 8l8 8M16 8l-8 8"/>',
    "down": '<path d="M8 10l4 4 4-4"/>',
}


def icon(name: str, color: str = TEXT, size: int = 20) -> QIcon:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
           f'{_ICONS[name].replace("{color}", color)}</svg>')
    pixmap = QPixmap(QSize(size * 2, size * 2))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)

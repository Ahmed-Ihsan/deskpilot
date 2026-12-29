"""Colours, stylesheet and icons of the popup.

The colours keep the meaning they have on aircraft displays: cyan is what the user set, green is
what is running, amber wants attention, red stops. Everything else is slate glass and white.
"""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

SLATE = "#1b2733"
TEXT = "#eff4f7"
MUTED = "#b7c5d0"
CYAN = "#8fdcf0"
GREEN = "#86dfab"
AMBER = "#f6c263"
RED = "#ff9a8f"

FONT_FAMILIES = ["Adwaita Sans", "Noto Sans Arabic UI", "Noto Sans Arabic", "Cantarell", "sans-serif"]
MONO_FAMILIES = ["Adwaita Mono", "Noto Sans Mono", "monospace"]
MIN_OPACITY, MAX_OPACITY = 0.6, 1.0


def clamp_opacity(opacity: float) -> float:
    """Below 0.6 the text is no longer readable over a white window."""
    return max(MIN_OPACITY, min(MAX_OPACITY, opacity))


def _rgba(color: str, alpha: float) -> str:
    red, green, blue = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    return f"rgba({red}, {green}, {blue}, {round(alpha * 255)})"


def stylesheet(opacity: float) -> str:
    raised = _rgba("#ffffff", 0.09)
    hover = _rgba("#ffffff", 0.16)
    edge = _rgba("#ffffff", 0.18)
    return f"""
* {{ font-size: 13px; color: {TEXT}; }}
QFrame#card {{ background: {_rgba(SLATE, clamp_opacity(opacity))}; border: 1px solid {edge}; border-radius: 18px; }}
QLabel {{ background: transparent; }}
QLabel#status {{ font-weight: 600; }}
QLabel#screenTitle {{ color: {MUTED}; }}
QLabel#screenNote {{ color: {MUTED}; font-size: 12px; }}

QTextBrowser {{ background: transparent; border: none; font-size: 15px; selection-background-color: #3f6f8c; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {hover}; border-radius: 4px; min-height: 28px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}

QFrame#composer {{ background: {_rgba("#2f4050", 0.86)}; border: 1px solid transparent; border-radius: 14px; }}
QFrame#composer[active="true"] {{ border-color: {_rgba(CYAN, 0.7)}; }}
QLineEdit {{ background: transparent; border: none; font-size: 15px; padding: 4px 2px; selection-background-color: #3f6f8c; }}

QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 9px; padding: 5px 10px; }}
QPushButton:hover {{ background: {hover}; }}
QPushButton:focus {{ border-color: {_rgba(CYAN, 0.8)}; }}
QPushButton:disabled {{ color: {_rgba(TEXT, 0.4)}; }}
QPushButton::menu-indicator {{ image: none; width: 0; }}
QPushButton[compact="true"] {{ padding: 0; min-width: 32px; max-width: 32px; min-height: 32px; max-height: 32px; }}
QPushButton[chip="true"] {{ color: {MUTED}; padding: 4px 8px; }}
QPushButton[chip="true"]:checked {{ color: {GREEN}; background: {_rgba(GREEN, 0.14)}; }}
QPushButton[outside="true"] {{ color: {AMBER}; }}
QPushButton#send {{ background: {CYAN}; }}
QPushButton#send:hover {{ background: #b3e9f7; }}
QPushButton#stop {{ background: {_rgba(RED, 0.22)}; }}
QPushButton#mic:pressed, QPushButton#mic[live="true"] {{ background: {GREEN}; }}

QFrame#preview {{ background: {_rgba("#37352b", 0.92)}; border: 1px solid {_rgba(AMBER, 0.55)}; border-radius: 14px; }}
QLabel#previewAction {{ font-weight: 600; font-size: 14px; }}
QPlainTextEdit#previewText {{ background: {raised}; border: 1px solid {edge}; border-radius: 8px; }}
QLabel#previewDecision {{ color: {MUTED}; }}
QPushButton#approve {{ background: {AMBER}; color: {SLATE}; font-weight: 600; padding: 8px 16px; }}
QPushButton#approve:hover {{ background: #ffd58a; }}
QPushButton#reject {{ background: {raised}; padding: 8px 16px; }}
QPushButton#approve:disabled {{ background: {raised}; color: {_rgba(TEXT, 0.4)}; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {MUTED}; border-radius: 5px; background: transparent; }}
QCheckBox::indicator:checked {{ background: {AMBER}; border-color: {AMBER}; }}
QCheckBox:focus {{ color: {CYAN}; }}

QMenu {{ background: #243240; border: 1px solid {edge}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 14px; border-radius: 7px; }}
QMenu::item:selected {{ background: {hover}; }}
QMenu::item:checked {{ color: {CYAN}; }}
QMenu::separator {{ height: 1px; background: {edge}; margin: 5px 8px; }}
QToolTip {{ background: #243240; color: {TEXT}; border: 1px solid {edge}; padding: 4px 6px; }}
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

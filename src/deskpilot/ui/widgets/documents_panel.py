"""The documents the user added: a short list with a remove button each, and a button to add more."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from deskpilot.events import DocumentInfo
from deskpilot.ui.strings import Translate
from deskpilot.ui.theme import INK, MUTED, icon, px

_HEAD, _ROW = 44, 30
_ROWS_SHOWN = 4
_NAME_WIDTH, _NAME_SIZE = 270, 13
_MARGIN = 10
#: Colour of the small tile with the kind of a file; the usual ones of each program, made softer.
_KINDS = {"pdf": "#ff9a8f", "docx": "#8fb8ff", "xlsx": "#86dfab", "csv": "#86dfab", "tsv": "#86dfab", "pptx": "#f6c263", "web": "#8fd3e8"}


class DocumentsPanel(QWidget):
    add_clicked = Signal()
    web_clicked = Signal()
    remove_clicked = Signal(str)

    def __init__(self, translate: Translate) -> None:
        super().__init__()
        self._t = translate
        self._shown: tuple[DocumentInfo, ...] = ()
        self.setObjectName("panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.summary = QLabel()
        self.summary.setObjectName("verdict")
        self.add_button = QPushButton(translate("documents_add"))
        self.add_button.setProperty("chip", "true")
        self.add_button.setIcon(icon("new", MUTED, 16))
        self.add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_button.clicked.connect(self.add_clicked)
        self.web_button = QPushButton(translate("web_search"))
        self.web_button.setProperty("chip", "true")
        self.web_button.setIcon(icon("web", MUTED, 16))
        self.web_button.setToolTip(translate("web_tip"))
        self.web_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.web_button.clicked.connect(self.web_clicked)
        head = QHBoxLayout()
        head.addWidget(self.summary, 1)
        head.addWidget(self.web_button)
        head.addWidget(self.add_button)

        self._rows = QVBoxLayout()
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(0)
        holder = QWidget()
        holder.setLayout(self._rows)
        self._scroll = QScrollArea()
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self._scroll.setWidget(holder)
        column = QVBoxLayout(self)
        column.setContentsMargins(_MARGIN + 2, 4, _MARGIN, 6)
        column.setSpacing(4)
        column.addLayout(head)
        column.addWidget(self._scroll)
        self.show_documents(())
        self.hide()

    def fit_text(self) -> None:
        """Another text size was chosen."""
        self.show_documents(self._shown)

    def show_documents(self, documents: Sequence[DocumentInfo]) -> None:
        self._shown = tuple(documents)
        while item := self._rows.takeAt(0):
            row = item.widget()  # the item forgets it as soon as it has no parent
            row.setParent(None)
            row.deleteLater()
        for document in reversed(documents):  # the newest is what the user just added
            self._rows.addWidget(self._row(document))
        self.summary.setText(self._t("documents_count", n=len(documents)) if documents else self._t("documents_none"))
        self._scroll.setVisible(bool(documents))
        rows = px(_ROW) * min(_ROWS_SHOWN, len(documents))
        self._scroll.setFixedHeight(rows)
        self.setFixedHeight(px(_HEAD) + (rows + 4 if documents else 0))

    def _row(self, document: DocumentInfo) -> QWidget:
        row = QWidget()
        row.setFixedHeight(px(_ROW))
        name = QLabel()
        name.setTextFormat(Qt.TextFormat.PlainText)  # file names are untrusted
        font = QFont(self.font())  # the label has no parent yet, and so not the style of the window
        font.setPixelSize(px(_NAME_SIZE))
        name.setText(QFontMetrics(font).elidedText(document.name, Qt.TextElideMode.ElideMiddle, px(_NAME_WIDTH)))
        words = self._t("documents_pages", n=document.pages) if document.pages else ""
        if document.scans_left:
            words = self._t("documents_scans", done=document.pages - document.scans_left, n=document.pages)
        amount = QLabel(words)
        amount.setObjectName("screenNote")
        remove = QPushButton()
        remove.setProperty("compact", "true")
        remove.setFixedSize(px(26), px(26))
        remove.setIcon(icon("close", MUTED, 16))
        remove.setIconSize(QSize(px(16), px(16)))
        label = self._t("documents_remove", name=document.name)
        remove.setToolTip(self._t("documents_remove_web" if document.web else "documents_remove_tip"))
        remove.setAccessibleName(label)
        remove.setCursor(Qt.CursorShape.PointingHandCursor)
        remove.clicked.connect(lambda: self.remove_clicked.emit(document.id))
        line = QHBoxLayout(row)
        line.setContentsMargins(4, 0, 0, 0)
        line.setSpacing(8)
        for widget in (_kind_tile("page.web" if document.web else document.name), name, amount):
            line.addWidget(widget)
        line.addStretch(1)
        line.addWidget(remove)
        return row


def _kind_tile(name: str) -> QLabel:
    kind = name.rpartition(".")[2].lower() if "." in name else ""
    kind = "".join(c for c in kind if c.isascii() and c.isalnum())[:4]
    tile = QLabel(kind.upper() or "TXT")
    tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
    tile.setFixedSize(px(38), px(20))
    tile.setStyleSheet(f"background: {_KINDS.get(kind, MUTED)}; color: {INK}; border-radius: 5px; "
                       f"font-size: {px(10)}px; font-weight: 600;")
    return tile

"""Reads a PDF. Run as a program of its own; see ``read_documents``.

    pdf_text.py text FILE           JSON: {"pages": [...], "outline": [[page, title], ...]}
    pdf_text.py picture FILE PAGE   PNG of one page (from 0), for pages that are scans

PDFium (Chrome's engine, part of PySide6) reads Arabic far better than pdftotext: from a page that
Chrome printed, 77 of 78 words against 42. It runs apart because a damaged PDF can crash the reader.
"""

from __future__ import annotations

import json
import sys
from typing import BinaryIO

UNREADABLE = 3
_PICTURE_SIDE = 1600


def main(argv: list[str], out: BinaryIO | None = None) -> int:
    out = out or sys.stdout.buffer
    from PySide6.QtCore import QBuffer, QIODevice, QModelIndex, QSize
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtPdf import QPdfBookmarkModel, QPdfDocument

    app = QGuiApplication([])  # noqa: F841 - Qt needs one alive
    document = QPdfDocument()
    if document.load(argv[1]) != QPdfDocument.Error.None_:
        return UNREADABLE
    if argv[0] == "picture":
        size = document.pagePointSize(int(argv[2]))
        scale = _PICTURE_SIDE / max(size.width(), size.height(), 1)
        page = document.render(int(argv[2]), QSize(round(size.width() * scale), round(size.height() * scale)))
        paper = QImage(page.size(), QImage.Format.Format_RGB32)
        paper.fill(0xFFFFFFFF)
        painter = QPainter(paper)
        painter.drawImage(0, 0, page)
        painter.end()
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        paper.save(buffer, "PNG")
        out.write(bytes(buffer.data()))
        return 0

    outline: list[tuple[int, str]] = []
    marks = QPdfBookmarkModel()
    marks.setDocument(document)

    def walk(parent: QModelIndex, depth: int) -> None:
        for row in range(marks.rowCount(parent) if depth < 6 else 0):
            index = marks.index(row, 0, parent)
            page = index.data(QPdfBookmarkModel.Role.Page.value)
            outline.append((int(page if page is not None else -1), str(index.data(QPdfBookmarkModel.Role.Title.value) or "")))
            walk(index, depth + 1)

    walk(QModelIndex(), 0)
    pages = [document.getAllText(page).text() for page in range(document.pageCount())]
    out.write(json.dumps({"pages": pages, "outline": outline}, ensure_ascii=False).encode("utf-8", "replace"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

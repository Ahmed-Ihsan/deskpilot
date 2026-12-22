"""Prints the text of a PDF, pages separated by form feeds. Run as a program of its own.

PDFium (Chrome's engine, part of PySide6) reads Arabic far better than pdftotext: from a page that
Chrome printed, 77 of 78 words against 42. It runs apart because a damaged PDF can crash the reader.
"""

from __future__ import annotations

import sys


def main(path: str) -> int:
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtPdf import QPdfDocument

    app = QCoreApplication([])  # noqa: F841 - Qt needs one alive
    document = QPdfDocument()
    if document.load(path) != QPdfDocument.Error.None_:
        return 3
    out = sys.stdout.buffer
    for page in range(document.pageCount()):
        out.write(document.getAllText(page).text().encode("utf-8", "replace") + b"\f")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))

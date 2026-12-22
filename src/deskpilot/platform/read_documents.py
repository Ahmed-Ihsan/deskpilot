"""Turns a file into text: PDF, Word, web pages and anything that is plain text."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

from deskpilot.core.documents import Document, DocumentError, make_document

log = logging.getLogger(__name__)

MAX_BYTES = 60 * 1024 * 1024
_MAX_CHARS = 3_000_000
_PDF_TIMEOUT_S = 90
#: Offered in the file dialog. Other files are accepted too, if they turn out to be text.
SUFFIXES = (".pdf", ".docx", ".txt", ".md", ".html", ".htm", ".csv", ".json", ".log", ".rst", ".srt", ".tex", ".py")
_SECRETS = (".env", ".pem", ".key", ".kdbx")


def read_document(path: Path) -> Document:
    """Raises DocumentError with the reason in both languages."""
    path = path.expanduser().resolve()
    if not path.is_file():
        raise DocumentError(f"{path.name}: not a file / ليس ملفاً")
    if path.suffix.lower() in _SECRETS or path.name.startswith(".env") or path.name.startswith("id_"):
        raise DocumentError(f"{path.name}: this kind of file holds secrets / هذا النوع من الملفات يحوي أسراراً")
    if path.stat().st_size > MAX_BYTES:
        raise DocumentError(f"{path.name}: larger than 60 MB / أكبر من 60 ميغابايت")
    kind = path.suffix.lower()
    try:
        if kind == ".pdf":
            pages, has_pages = _pdf(path), True
        elif kind == ".docx":
            pages, has_pages = [_docx(path)], False
        else:
            text = _plain(path)
            pages, has_pages = [_html(text) if kind in (".html", ".htm") else text], False
    except OSError as exc:
        raise DocumentError(f"{path.name}: could not be read / تعذرت قراءته ({exc.strerror})") from exc
    if sum(map(len, pages)) > _MAX_CHARS:
        raise DocumentError(f"{path.name}: too much text / نصه طويل جداً")
    document = make_document(path, pages, has_pages)
    if document.characters < 3:
        reason = ("it holds pictures of pages, not text / صفحاته صور وليست نصاً" if kind == ".pdf" else "it is empty / إنه فارغ")
        english, arabic = reason.split(" / ")
        raise DocumentError(f"{path.name}: {english} / {path.name}: {arabic}")
    return document


def _pdf(path: Path) -> list[str]:
    pdfium = [sys.executable, "-I", str(Path(__file__).with_name("pdf_text.py")), str(path)]
    # With conda's Python, Qt can meet a mix of system and conda libraries unless conda's come first.
    own_libraries = {**os.environ, "LD_LIBRARY_PATH": str(Path(sys.base_prefix) / "lib")}
    attempts = [(pdfium, None), (pdfium, own_libraries)]
    if shutil.which("pdftotext"):
        attempts.append((["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"], None))
    for argv, env in attempts:
        try:
            done = subprocess.run(argv, capture_output=True, timeout=_PDF_TIMEOUT_S, stdin=subprocess.DEVNULL, env=env,
                                  check=False)
        except subprocess.TimeoutExpired:
            raise DocumentError(f"{path.name}: took too long to read / استغرقت قراءته وقتاً طويلاً") from None
        if done.returncode == 0:
            return done.stdout.decode("utf-8", "replace").split("\f")[:-1] or [""]
        log.debug("%s could not read a PDF: %s", argv[0], done.stderr[-300:])
        if done.returncode == 3:
            break  # the reader works, the file does not
    raise DocumentError(f"{path.name}: damaged or locked with a password / تالف أو محمي بكلمة مرور")


def _docx(path: Path) -> str:
    word = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    try:
        with zipfile.ZipFile(path) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > MAX_BYTES:
                raise DocumentError(f"{path.name}: too much text / نصه طويل جداً")
            root = ElementTree.fromstring(archive.read(info))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError):
        raise DocumentError(f"{path.name}: damaged or not a Word file / تالف أو ليس ملف Word") from None
    lines = []
    for row in root.iter():
        if row.tag == f"{word}tr":  # a table row on one line, its cells apart
            cells = ["".join(t.text or "" for t in cell.iter(f"{word}t")) for cell in row.iter(f"{word}tc")]
            lines.append("   ".join(cells))
        elif row.tag == f"{word}p" and not _in_table(row, root, word):
            style = row.find(f"{word}pPr/{word}pStyle")
            text = "".join(t.text or "" for t in row.iter(f"{word}t"))
            heading = style is not None and "heading" in style.get(f"{word}val", "").lower()
            lines.append(f"\n# {text}\n" if heading and text else f"{text}\n")
    return "\n".join(lines)


def _in_table(paragraph: ElementTree.Element, root: ElementTree.Element, word: str) -> bool:
    inside = getattr(_in_table, "cache", None)
    if inside is None or inside[0] is not root:
        inside = (root, {id(p) for table in root.iter(f"{word}tbl") for p in table.iter(f"{word}p")})
        _in_table.cache = inside  # type: ignore[attr-defined]
    return id(paragraph) in inside[1]


class _Text(HTMLParser):
    _BREAKS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        self._hidden += tag in ("script", "style")
        if tag in self._BREAKS:
            self.parts.append("\n\n# " if tag in ("h1", "h2", "h3") else "\n")
        elif tag in ("td", "th"):
            self.parts.append("   ")

    def handle_endtag(self, tag: str) -> None:
        self._hidden -= tag in ("script", "style") and self._hidden > 0
        if tag in self._BREAKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            words = " ".join(data.split())
            before, after = (" " if data[i:i + 1].isspace() else "" for i in (0, len(data) - 1))
            self.parts.append(f"{before}{words}{after}" if words else " ")


def _html(text: str) -> str:
    parser = _Text()
    parser.feed(text)
    return "".join(parser.parts)


def _plain(path: Path) -> str:
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    if b"\x00" in data[:8192]:
        raise DocumentError(f"{path.name}: this kind of file is not supported / هذا النوع من الملفات غير مدعوم")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1256", "replace")  # older Arabic text files on Windows

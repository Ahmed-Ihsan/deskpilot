"""Turns a file into text that keeps its structure: headings, tables and pages.

PDF, Word, PowerPoint, Excel, CSV, web pages and anything that is plain text. Headings become lines
that start with "# " and table rows carry their column names (see ``core/tables.py``).
"""

from __future__ import annotations

import csv
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import zlib
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

from deskpilot.core.documents import Document, DocumentError, make_document, words_of
from deskpilot.core.secret_files import holds_secrets
from deskpilot.core.tables import table_text, tables_in_layout
from deskpilot.platform.pdf_text import UNREADABLE

log = logging.getLogger(__name__)

MAX_BYTES = 60 * 1024 * 1024
_MAX_CHARS = 3_000_000
#: Cells of a sheet once every row is as wide as the widest one.
_MAX_CELLS = 10_000_000
_PDF_TIMEOUT_S = 90
#: A page with fewer characters than this is taken for a picture of a page.
_SCAN_CHARS = 25


def read_document(path: Path) -> Document:
    """Raises DocumentError with the reason in both languages."""
    path = path.expanduser().resolve()
    if not path.is_file():
        raise DocumentError(f"{path.name}: not a file / ليس ملفاً")
    if holds_secrets(path.name):
        raise DocumentError(f"{path.name}: this kind of file holds secrets / هذا النوع من الملفات يحوي أسراراً")
    if path.stat().st_size > MAX_BYTES:
        raise DocumentError(f"{path.name}: larger than 60 MB / أكبر من 60 ميغابايت")
    kind = path.suffix.lower()
    scans: tuple[int, ...] = ()
    try:
        if kind == ".pdf":
            pages, scans = _pdf(path)
            has_pages = True
        elif kind in _OFFICE:
            pages, has_pages = _OFFICE[kind](path), kind != ".docx"
        else:
            text = _plain(path)
            if kind in (".html", ".htm"):
                text = _html(text)
            elif kind in (".csv", ".tsv"):
                text = table_text(list(csv.reader(text.splitlines(), delimiter="\t" if kind == ".tsv" else _delimiter(text))))
            pages, has_pages = [text], False
    except OSError as exc:
        raise DocumentError(f"{path.name}: could not be read / تعذرت قراءته ({exc.strerror})") from exc
    except (zipfile.BadZipFile, zlib.error, LookupError, ElementTree.ParseError, csv.Error, ValueError, EOFError,
            RuntimeError):  # RuntimeError: locked with a password, or packed in an unknown way
        raise DocumentError(f"{path.name}: damaged or of another kind than its name says / تالف أو من نوع آخر غير اسمه") from None
    if sum(map(len, pages)) > _MAX_CHARS:
        raise _too_much_text(path)
    document = make_document(path, pages, has_pages, scans)
    if document.characters < 3 and not scans:
        raise DocumentError(f"{path.name}: it is empty / إنه فارغ")
    return document


def _too_much_text(path: Path) -> DocumentError:
    return DocumentError(f"{path.name}: too much text / نصه طويل جداً")


def _delimiter(text: str) -> str:
    first = text.split("\n", 1)[0]
    return max(",;\t", key=first.count)


# ---------------------------------------------------------------- PDF

#: First argument that makes the packaged program read a PDF instead of starting.
READ_PDF = "--read-pdf"


def _run_pdfium(*arguments: str) -> bytes | None:
    """Output of ``pdf_text.py``; None if PDFium cannot run here. Raises DocumentError for a bad file."""
    if getattr(sys, "frozen", False):
        return _run_pdfium_packaged(*arguments)
    argv = [sys.executable, "-I", str(Path(__file__).with_name("pdf_text.py")), *arguments]
    base = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    # With conda's Python, Qt can meet a mix of system and conda libraries unless conda's come first.
    for env in (base, {**base, "LD_LIBRARY_PATH": str(Path(sys.base_prefix) / "lib")}):
        done = _run(argv, arguments[1], env)
        if done.returncode == 0:
            return done.stdout
        if done.returncode == UNREADABLE:
            raise _unreadable(arguments[1])
        log.debug("PDFium did not run: %s", done.stderr[-300:])
    return None


def _unreadable(path: str) -> DocumentError:
    return DocumentError(f"{Path(path).name}: damaged or locked with a password / تالف أو محمي بكلمة مرور")


def _run_pdfium_packaged(*arguments: str) -> bytes | None:
    """The packaged program has no Python to call, so it calls itself. A Windows program without a console
    has no output either, so the result comes in a file."""
    with tempfile.TemporaryDirectory() as folder:
        result = Path(folder) / "result"
        done = _run([sys.executable, READ_PDF, str(result), *arguments], arguments[1],
                    {**os.environ, "QT_QPA_PLATFORM": "offscreen"})
        if done.returncode == UNREADABLE:
            raise _unreadable(arguments[1])
        return result.read_bytes() if done.returncode == 0 and result.exists() else None


def _run(argv: list[str], path: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, capture_output=True, timeout=_PDF_TIMEOUT_S, stdin=subprocess.DEVNULL, env=env, check=False)
    except subprocess.TimeoutExpired:
        raise DocumentError(f"{Path(path).name}: took too long to read / استغرقت قراءته وقتاً طويلاً") from None


def _pdf(path: Path) -> tuple[list[str], tuple[int, ...]]:
    """Text per page with headings and tables marked, and the pages that are only pictures."""
    layout: list[str] = []
    if shutil.which("pdftotext"):
        done = _run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"], str(path))
        if done.returncode == 0:
            layout = done.stdout.decode("utf-8", "replace").split("\f")[:-1]
    outline: list[tuple[int, str]] = []
    if (output := _run_pdfium("text", str(path))) is not None:
        data = json.loads(output)
        pages, outline = data["pages"], data["outline"]
    elif layout:
        pages = layout
    else:
        raise DocumentError(f"{path.name}: damaged or locked with a password / تالف أو محمي بكلمة مرور")
    pages = _without_running_lines([page.replace("\r\n", "\n") for page in pages])
    scans = tuple(i for i, page in enumerate(pages) if len(re.sub(r"\s", "", page)) < _SCAN_CHARS)
    titles: dict[int, list[str]] = {}
    for number, title in outline:
        titles.setdefault(number, []).append(" ".join(title.split()))
    finished = []
    for number, page in enumerate(pages):
        page = _mark_headings(re.sub(r"(?<=[a-z])-\n(?=[a-z])", "", page), titles.get(number, []))
        tables = tables_in_layout(layout[number]) if number < len(layout) else []
        # pdftotext may have broken the words; a table made of words the page does not have is worse than none.
        known = set(words_of(page))
        good = [t for t in tables if (found := words_of(t)) and sum(w in known for w in found) >= 0.85 * len(found)]
        finished.append("\n\n".join([page, *good]))
    return finished, scans


def _without_running_lines(pages: list[str]) -> list[str]:
    """Drop headers and footers: the same first or last lines, page numbers aside, on most pages."""
    if len(pages) < 4:
        return pages

    def shape(line: str) -> str:
        return re.sub(r"[\d٠-٩]+", "#", " ".join(line.split()))

    edges = Counter()
    split_pages = [[line for line in page.split("\n")] for page in pages]
    for lines in split_pages:
        full = [shape(line) for line in lines if line.strip()]
        edges.update({*full[:2], *full[-2:]})
    running = {line for line, count in edges.items() if line and count >= max(3, 0.5 * len(pages))}
    kept = []
    for lines in split_pages:
        full = [i for i, line in enumerate(lines) if line.strip()]
        drop = {i for i in (*full[:2], *full[-2:]) if shape(lines[i]) in running}
        kept.append("\n".join(line for i, line in enumerate(lines) if i not in drop))
    return kept


def _mark_headings(page: str, titles: list[str]) -> str:
    wanted = {"".join(words_of(title)) for title in titles if title}
    lines = []
    for line in page.split("\n"):
        if wanted and len(line) < 150 and "".join(words_of(line)) in wanted and line.strip():
            lines.append(f"\n# {' '.join(line.split())}\n")
        else:
            lines.append(line)
    return "\n".join(lines)


def picture_of_page(path: Path, page: int) -> bytes:
    """A PNG of one page (from 0), for reading a scan. Raises DocumentError."""
    picture = _run_pdfium("picture", str(path), str(page))
    if not picture:
        raise DocumentError(f"{path.name}: its pages cannot be shown / تعذر عرض صفحاته")
    return picture


# ---------------------------------------------------------------- Office files

def _part(archive: zipfile.ZipFile, name: str) -> ElementTree.Element:
    info = archive.getinfo(name)
    if info.file_size > MAX_BYTES:
        raise _too_much_text(Path(archive.filename or name))
    return ElementTree.fromstring(archive.read(info))


def _numbered(archive: zipfile.ZipFile, pattern: str) -> list[str]:
    found = [(int(m[1]), name) for name in archive.namelist() if (m := re.fullmatch(pattern, name))]
    return [name for _, name in sorted(found)]


def _docx(path: Path) -> list[str]:
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

    def text_of(element: ElementTree.Element) -> str:
        return "".join(t.text or "" for t in element.iter(f"{w}t"))

    lines: list[str] = []

    def walk(parent: ElementTree.Element) -> None:
        for item in parent:
            if item.tag == f"{w}tbl":
                rows = [[" ".join(map(text_of, cell.iter(f"{w}p"))) for cell in row.findall(f"{w}tc")] for row in item.findall(f"{w}tr")]
                lines.append(table_text(rows))
            elif item.tag == f"{w}p":
                style = item.find(f"{w}pPr/{w}pStyle")
                name = style.get(f"{w}val", "").lower() if style is not None else ""
                text = text_of(item)
                lines.append(f"# {text}" if text and ("heading" in name or name == "title") else text)
            elif item.tag in (f"{w}sdt", f"{w}sdtContent"):
                walk(item)

    with zipfile.ZipFile(path) as archive:
        root = _part(archive, "word/document.xml")
    walk(root.find(f"{w}body") if root.find(f"{w}body") is not None else root)
    return ["\n\n".join(lines)]


def _pptx(path: Path) -> list[str]:
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    slides = []
    with zipfile.ZipFile(path) as archive:
        for name in _numbered(archive, r"ppt/slides/slide(\d+)\.xml"):
            root = _part(archive, name)
            tables = [table_text([["".join(t.text or "" for t in cell.iter(f"{a}t")) for cell in row.findall(f"{a}tc")]
                                  for row in table.findall(f"{a}tr")]) for table in root.iter(f"{a}tbl")]
            in_tables = {id(p) for table in root.iter(f"{a}tbl") for p in table.iter(f"{a}p")}
            texts = ["".join(t.text or "" for t in p.iter(f"{a}t")) for p in root.iter(f"{a}p") if id(p) not in in_tables]
            texts = [text for text in texts if text.strip()]
            slides.append("\n\n".join([*(f"# {t}" if i == 0 else t for i, t in enumerate(texts)), *tables]))
    return slides


def _xlsx(path: Path) -> list[str]:
    m = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    sheets = []
    characters = 0  # counted on the way: a small file can name one long text thousands of times
    with zipfile.ZipFile(path) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = ["".join(t.text or "" for t in item.iter(f"{m}t")) for item in _part(archive, "xl/sharedStrings.xml").findall(f"{m}si")]
        names = [sheet.get("name", "") for sheet in _part(archive, "xl/workbook.xml").iter(f"{m}sheet")]
        for number, part in enumerate(_numbered(archive, r"xl/worksheets/sheet(\d+)\.xml")):
            rows, widest = [], 0
            for row in _part(archive, part).iter(f"{m}row"):
                cells: dict[int, str] = {}
                for cell in row.findall(f"{m}c"):
                    letters = re.match(r"[A-Z]*", cell.get("r", ""))[0]  # type: ignore[index]
                    column = 0
                    for letter in letters:
                        column = column * 26 + ord(letter) - 64
                    value = cell.findtext(f"{m}v") or "".join(t.text or "" for t in cell.iter(f"{m}t"))
                    if cell.get("t") == "s" and value.isdigit():
                        value = shared[int(value)]
                    cells[(column or len(cells) + 1) - 1] = value
                    characters += len(value)
                    if characters > _MAX_CHARS:
                        raise _too_much_text(path)
                if cells and max(cells) < 1000:
                    rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
                    widest = max(widest, len(rows[-1]))
                    if widest * len(rows) > _MAX_CELLS:
                        raise _too_much_text(path)
            title = names[number] if number < len(names) else ""
            sheets.append(f"# {title}\n\n{table_text(rows)}" if title else table_text(rows))
    return sheets


_OFFICE = {".docx": _docx, ".pptx": _pptx, ".xlsx": _xlsx}


# ---------------------------------------------------------------- text

class _Text(HTMLParser):
    _BREAKS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table"}
    _HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
    _CODE = frozenset({"script", "style", "noscript", "template", "svg"})
    #: Around the text of a page. A form is not among them: some sites put the whole page into one.
    _AROUND = frozenset({"nav", "footer", "aside", "button", "select"})
    #: Elements that are followed to know what is inside what. An end tag also closes what was left open in it.
    _FRAMES = _CODE | _AROUND | {"header", "body", "div", "section", "article", "main", "table", "td", "ul", "ol", "form"}

    def __init__(self, everything: bool = False) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.title = ""
        self._everything = everything
        self._hiding = self._CODE if everything else self._CODE | self._AROUND
        self._open: list[tuple[str, bool, int]] = []  # (element, its text is left out, where its text begins)
        self._count: Counter[str] = Counter()  # of the open elements, which can be very many
        self._heading = -1  # where the last heading begins
        self._in_heading = self._in_title = self._titled = False

    @property
    def _hidden(self) -> bool:
        return bool(self._open) and self._open[-1][1]

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in self._HEADINGS:
            self._in_heading = True
        elif tag in self._BREAKS:
            self._in_heading = False
        if tag in self._FRAMES:
            # Questions that open their answer are buttons in a heading.
            hides = tag in self._hiding and not (tag == "button" and self._in_heading)
            self._open.append((tag, self._hidden or hides, len(self.parts)))
            self._count[tag] += 1
        self._in_title = tag == "title" and not self._titled and not self._hidden
        if self._hidden:
            return
        if tag in self._HEADINGS:
            self._heading = len(self.parts)
        if tag in self._BREAKS:
            self.parts.append("\n\n# " if tag in ("h1", "h2", "h3") else "\n")
        elif tag in ("td", "th"):
            self.parts.append("   ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title" and self._in_title:
            self._in_title, self._titled = False, True
        if tag in self._HEADINGS:
            self._in_heading = False
        if self._count[tag]:
            name = ""
            while name != tag:
                name, _, begin = self._open.pop()
                self._count[name] -= 1
            if tag == "header" and self._is_around(begin):
                del self.parts[begin:]
        if tag in self._BREAKS and not self._hidden:
            self.parts.append("\n")

    def _is_around(self, begin: int) -> bool:
        """A header with a heading, or of an article, belongs to the text. Another one is the top of a site."""
        return not (self._everything or self._heading >= begin or self._count["article"] or self._count["main"])

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._hidden:
            words = " ".join(data.split())
            before, after = (" " if data[i:i + 1].isspace() else "" for i in (0, len(data) - 1))
            self.parts.append(f"{before}{words}{after}" if words else " ")


def _parse(html: str, everything: bool = False) -> _Text:
    parser = _Text(everything)
    parser.feed(html)
    parser.close()
    return parser


def _joined(page: _Text) -> str:
    return re.sub(r"\n\s*\n[ \t]*", "\n\n", "".join(page.parts)).strip()


def page_parts(html: str) -> tuple[str, str]:
    """The title of a web page, and its text without menus, footer and the top of the site."""
    page = _parse(html)
    return " ".join(page.title.split()), _joined(page)


#: With less text than this, what stands around the text is taken along: it may be all there is.
_LITTLE_TEXT = 200


def _html(html: str) -> str:
    title, text = page_parts(html)
    if len(text) < _LITTLE_TEXT:
        text = _joined(_parse(html, everything=True))
    return text if title in text else f"# {title}\n\n{text}".strip()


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

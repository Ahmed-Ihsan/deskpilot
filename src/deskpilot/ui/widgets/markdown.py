"""The markdown that the models write, taken apart into blocks and spans.

Nothing here knows Qt or HTML: what is not one of the few marks below stays as it was written.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace

from deskpilot.core.formulas import readable

_LRI, _PDI = "\u2066", "\u2069"
_ISOLATED = re.compile("[\u2066-\u2068][^\u2069]*\u2069")

_FENCE = re.compile(r"^(\s*)```\s*([^\s`]*)[^`]*$")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
_ITEM = re.compile(r"^(\s*)(?:[-*•+]\s+|(\d+)[.)]\s+)(.*)$")
_DEEPEST = 4  # levels of a list; the window is narrow
_TASK = re.compile(r"^\[([ xX])\]\s+")
_QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
_RULE = re.compile(r"^\s{0,3}(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$")
_DELIMITER = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")
#: A bar inside code, a formula or after a backslash does not end a cell.
_CELL = re.compile("(?:`[^`]*`|\u2066[^\u2069]*\u2069|\\\\.|[^|])+|\\|")
_BREAK = re.compile(r"\s*<br\s*/?>\s*", re.IGNORECASE)
#: A source mark like [B] on a line of its own belongs to the sentence before it.
_LONE_CITATION = re.compile(r"(?<=\S)\s*\n\s*(?=(?:\[[A-Z]\d?\][\s,.،]*)+(?:\n|$))")

#: Without the marks that turn text around: an address must read as it is.
_IN_ADDRESS = r"[^\s()<>`\u200e\u200f\u202a-\u202e\u2066-\u2069]"
_ADDRESS = rf"https?://(?:{_IN_ADDRESS}|\({_IN_ADDRESS}*\))+"
_INLINE = re.compile(
    r"`(?P<code>[^`\n]+)`"
    rf"|!?\[(?P<label>[^\]\n]+)\]\((?P<target>{_ADDRESS})(?:\s+\"[^\"\n]*\")?\)"
    r"|\*\*\*(?P<strong>[^*\n]+)\*\*\*"
    r"|\*\*(?P<bold>(?:[^*\n]|(?<!\*)\*(?!\*))+)\*\*"
    r"|~~(?P<struck>[^~\n]+)~~"
    r"|(?<![\w*])\*(?P<aside>[^\s*](?:[^*\n]*[^\s*])?)\*(?![\w*])"
    rf"|(?P<address>{_ADDRESS})(?<![.,;:!?،؛؟»\"'*~])"
    r"|(?P<source>\[[A-Z]\d?\])")
_LOOKS_LIKE_ADDRESS = re.compile(r"://|^[\w-]+(?:\.[\w-]+)+(?:/\S*)?$")


@dataclass(frozen=True)
class Line:
    """A paragraph, a heading or an item of a list."""

    text: str
    rtl: bool
    heading: int = 0
    depth: int = 0
    mark: str = ""
    quoted: bool = False


@dataclass(frozen=True)
class Code:
    language: str
    source: str


@dataclass(frozen=True)
class Table:
    #: The first row is the header; all rows are equally long.
    rows: tuple[tuple[str, ...], ...]
    #: "left", "right", "center" or "" for each column
    sides: tuple[str, ...]
    rtl: bool


@dataclass(frozen=True)
class Rule:
    pass


Block = Line | Code | Table | Rule


@dataclass(frozen=True)
class Span:
    text: str
    bold: bool = False
    code: bool = False
    aside: bool = False
    struck: bool = False
    source: bool = False
    link: str = ""


def reads_rtl(text: str, otherwise: bool = False) -> bool:
    """The direction of a line, from its words rather than from the code and addresses in it."""
    text = _ISOLATED.sub("", text)
    words = re.sub(rf"`[^`\n]*`|{_ADDRESS}", " ", text)
    for part in (words, text):
        kinds = [kind for kind in map(_kind, part.split()) if kind]
        if kinds:
            return kinds[0] != "L" or 2 * kinds.count("L") < len(kinds)
    return otherwise


def _kind(word: str) -> str:
    """The direction of the first letter in ``word``; empty when it has none."""
    return next((kind for kind in map(unicodedata.bidirectional, word) if kind in ("L", "R", "AL")), "")


def parse(text: str, finished: bool = True) -> list[Block]:
    """The blocks of ``text``. While it still arrives, what is incomplete at its end is held back."""
    if not finished:
        text = _hold_back(text)
    text = readable(_LONE_CITATION.sub(" ", text))
    rtl = reads_rtl(re.sub(r"```.*?(?:```|\Z)", "", text, flags=re.DOTALL))
    lines = text.strip("\n").split("\n")
    blocks: list[Block] = []
    at = 0
    while at < len(lines):
        line = lines[at]
        at += 1
        if fence := _FENCE.match(line):
            inside = []
            while at < len(lines) and not lines[at].lstrip().startswith("```"):
                inside.append(_without_indent(lines[at], len(fence[1])))
                at += 1
            at += 1
            blocks.append(Code(fence[2][:20], "\n".join(inside)))
        elif at < len(lines) and (sides := _table_sides(line, lines[at])):
            rows = [_cells(line)]
            at += 1
            while at < len(lines) and "|" in lines[at] and lines[at].strip():
                rows.append(_cells(lines[at]))
                at += 1
            blocks.append(_table(rows, sides, rtl))
        elif not line.strip():
            continue  # paragraphs are kept apart by their margin
        elif _RULE.match(line):
            blocks.append(Rule())
        else:
            blocks.append(_line(line, rtl))
    while blocks and isinstance(blocks[-1], Rule):  # nothing follows that it could set apart
        blocks.pop()
    return _aligned_lists(blocks)


def spans(text: str) -> list[Span]:
    return _spans(text, Span(""))


def _spans(text: str, style: Span) -> list[Span]:
    found: list[Span] = []
    at = 0
    for match in _INLINE.finditer(text):
        if match.start() > at:
            found.append(replace(style, text=text[at:match.start()]))
        at = match.end()
        kind, inner = match.lastgroup, match[match.lastgroup]
        if kind == "code":
            found.append(replace(style, text=inner, code=True))
        elif kind == "target":
            label = match["label"]
            if _LOOKS_LIKE_ADDRESS.search(label.strip("*` ")) and label not in inner:
                label = inner  # it names another place than it leads to
            found += _spans(label, replace(style, link=inner)) if not style.link else [replace(style, text=label)]
        elif kind == "address":
            found.append(replace(style, text=inner, link=style.link or inner))
        elif kind == "source":
            found.append(replace(style, text=inner, source=True))
        else:
            change = {"strong": "bold"}.get(kind, kind)
            found += _spans(inner, replace(style, **{change: True}))
    if at < len(text):
        found.append(replace(style, text=text[at:]))
    return found


def _line(line: str, rtl: bool) -> Line:
    quoted = False
    while quote := _QUOTE.match(line):
        line, quoted = quote[1], True
    if heading := _HEADING.match(line):
        words = heading[2].replace("**", "")
        return Line(words, reads_rtl(words, rtl), heading=len(heading[1]), quoted=quoted)
    if item := _ITEM.match(line):
        words, mark = item[3], f"{item[2]}." if item[2] else "•"
        if task := _TASK.match(words):
            words, mark = words[task.end():], "☐" if task[1] == " " else "☑"
        return Line(words, reads_rtl(words, rtl), depth=1 + len(item[1].expandtabs(4)), mark=mark, quoted=quoted)
    return Line(line.strip(), reads_rtl(line, rtl), quoted=quoted)


def _aligned_lists(blocks: list[Block]) -> list[Block]:
    """All items of a list begin at the same side, also a command in an Arabic one.

    Until here their depth is the number of spaces before them; models use two, three or four.
    """
    at = 0
    while at < len(blocks):
        end = at
        while end < len(blocks) and isinstance(blocks[end], Line) and blocks[end].depth:
            end += 1
        if end > at:
            rtl = 2 * sum(item.rtl for item in blocks[at:end]) >= end - at
            indents: list[int] = []
            for number, item in enumerate(blocks[at:end], at):
                while indents and indents[-1] >= item.depth:
                    indents.pop()
                indents.append(item.depth)
                blocks[number] = replace(_turned(item, rtl), depth=min(len(indents), _DEEPEST))
        at = max(end, at + 1)
    return blocks


def _turned(item: Line, rtl: bool) -> Line:
    if item.rtl == rtl:
        return item
    mark = _LRI if rtl else "\u2067"
    return replace(item, rtl=rtl, text=f"{mark}{item.text}{_PDI}")


def _without_indent(line: str, width: int) -> str:
    return line[min(width, len(line) - len(line.lstrip())):].expandtabs(4).rstrip()


# ---------------------------------------------------------------- tables

def _cells(line: str) -> list[str]:
    cells, open_cell = [], ""
    for piece in _CELL.findall(line.strip().removeprefix("|")):
        if piece == "|":
            cells.append(open_cell)
            open_cell = ""
        else:
            open_cell = piece
    if open_cell.strip():
        cells.append(open_cell)
    return [_BREAK.sub("\u2028", cell.replace("\\|", "|").strip()) for cell in cells]


def _table_sides(header: str, delimiter: str) -> tuple[str, ...]:
    """The side of each column; empty when these two lines do not begin a table."""
    if "|" not in header or "|" not in delimiter or not _DELIMITER.match(delimiter):
        return ()
    marks = _cells(delimiter)
    if len(marks) != len(_cells(header)):
        return ()
    names = {(True, True): "center", (True, False): "left", (False, True): "right", (False, False): ""}
    return tuple(names[mark.startswith(":"), mark.endswith(":")] for mark in marks)


def _table(rows: list[list[str]], sides: tuple[str, ...], rtl: bool) -> Table:
    width = len(sides)
    even = []
    for row in rows:
        if len(row) > width:  # nothing that was said may get lost
            row = [*row[:width - 1], " | ".join(row[width - 1:])]
        even.append(tuple(row + [""] * (width - len(row))))
    turned = [reads_rtl(cell, rtl) for row in even for cell in row if cell]
    return Table(tuple(even), sides, 2 * sum(turned) >= len(turned) if turned else rtl)


# ---------------------------------------------------------------- answers that still arrive

_BARE_MARK = re.compile(r"\s*(?:>\s*)?(?:#{1,6}|[-*•+>]|\d{1,3}[.)]|-{2,}|\*{2,}|`{1,2})?\s*")
#: What may be hidden is short: a bracket or a dollar that means nothing must not hide a sentence.
_OPEN_LINK = re.compile(r"(?<!\\)!?\[(?:[^\]\n]{0,60}|[^\]\n]{1,200}\]\([^)\n]*(?:\([^)\n]*\)[^)\n]*)*)$")
_OPEN_FORMULA = re.compile(r"\\(?:[(\[](?:(?!\\[)\]]).){0,200})?$|(?<![$\\\w])\$(?![\s\d$])[^$]{0,60}$")


def _hold_back(text: str) -> str:
    """``text`` without the marks at its end that only mean something with what follows."""
    *before, last = text.split("\n")
    in_code = sum(line.lstrip().startswith("```") for line in before) % 2
    if in_code:
        return "\n".join(before) if re.fullmatch(r"\s*`{1,2}", last) else text
    if last.lstrip().startswith("```"):
        return text
    lines = before if _BARE_MARK.fullmatch(last) else [*before, _closed(last)]
    arrived = [*before, last] if last else before
    begin = len(arrived)
    while begin and arrived[begin - 1].lstrip().startswith("|"):
        begin -= 1
    rows = arrived[begin:]
    if len(rows) == 1 or len(rows) == 2 and not _table_sides(*rows) and re.fullmatch(r"[\s|:-]*", rows[1]):
        lines = arrived[:begin]  # it may become the head of a table
    return "\n".join(lines)


def _closed(line: str) -> str:
    """The last line with its open marks closed, or left out when nothing stands in them yet."""
    ends = ""
    if line.count("`") % 2:
        begin = line.rindex("`")
        if not line[begin + 1:].strip():
            line = line[:begin]
        else:
            line, ends = line[:begin], line[begin:] + "`"
    plain = re.sub(r"`[^`]*`", lambda code: "x" * len(code[0]), line)
    if not ends:
        for form in (_OPEN_FORMULA, _OPEN_LINK):
            if match := form.search(plain):
                line, plain = line[:match.start()], plain[:match.start()]
    line += ends
    plain += "x" * len(ends)
    for mark in ("**", "~~"):
        if plain.count(mark) % 2:
            if plain.endswith(mark):
                line = line[:-2]
            else:
                line = line.removesuffix(mark[0]) + mark
            plain = line
    if re.search(r"(?<![*~])[*~]$|\$$", line) and line.count(line[-1]) % 2:  # half of a mark
        line = line[:-1]
    return line

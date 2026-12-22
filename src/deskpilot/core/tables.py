"""Tables as text that keeps every value next to its column name.

"Monitor arm 3 38.50 115.50" leaves a model guessing which number is the price. Written as
"Item: Monitor arm | Qty: 3 | Unit price: 38.50 | Amount: 115.50" there is nothing to guess, and a
row still makes sense after a long table was cut into passages.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

_NUMBER = re.compile(r"^[\s\d.,٠-٩%$€£+\-–/:()]+$")
_GAP = re.compile(r"\s{3,}")


def table_text(rows: Sequence[Sequence[str]]) -> str:
    """Rows of cells, the first being the header if it looks like one."""
    rows = [[" ".join(cell.split()) for cell in row] for row in rows]
    rows = [row for row in rows if any(row)]
    if not rows:
        return ""
    width = max(map(len, rows))
    rows = [row + [""] * (width - len(row)) for row in rows]
    header = rows[0]
    if len(rows) < 2 or width < 2 or not _is_header(header):
        return "\n".join(" | ".join(cell for cell in row if cell) for row in rows)
    return "\n".join(
        " | ".join(f"{name}: {cell}" if name else cell for name, cell in zip(header, row, strict=True) if cell)
        for row in rows[1:])


def _is_header(row: Sequence[str]) -> bool:
    named = [cell for cell in row if cell]
    return len(named) >= max(2, len(row) - 1) and not any(_NUMBER.match(cell) for cell in named) and all(
        len(cell) <= 60 for cell in named)


def tables_in_layout(page: str) -> list[str]:
    """Tables in text whose columns are kept apart by spaces, as ``pdftotext -layout`` writes it."""
    found, block = [], []
    for line in [*page.split("\n"), ""]:
        cells = [(m.start(), m.end()) for m in re.finditer(r"\S+(?:\s{1,2}\S+)*", line)]
        if len(cells) >= 2:
            block.append((line, cells))
            continue
        if not line.strip() and block and len(block) < 400 and line != "":
            continue
        if len(block) >= 3 and (text := _aligned(block)):
            found.append(text)
        block = []
    return found


def _aligned(block: list[tuple[str, list[tuple[int, int]]]]) -> str:
    """Put each cell under the header it overlaps or is nearest to."""
    columns = block[0][1]
    if len(columns) < 2:
        return ""
    rows = [[block[0][0][a:b] for a, b in columns]]
    for line, cells in block[1:]:
        if len(cells) > len(columns):
            return ""  # not one table with this header
        row = [""] * len(columns)
        for start, end in cells:
            best = min(range(len(columns)), key=lambda i: _distance((start, end), columns[i]))
            row[best] = f"{row[best]} {line[start:end]}".strip()
        rows.append(row)
    return table_text(rows) if _is_header(rows[0]) else ""


def _distance(a: tuple[int, int], b: tuple[int, int]) -> float:
    apart = max(a[0], b[0]) - min(a[1], b[1])
    # When both overlap or miss, columns are aligned at the left (text) or at the right (numbers).
    return max(0, apart) * 10 + min(abs(a[0] - b[0]), abs(a[1] - b[1]))

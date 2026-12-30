"""A folder of code that can be listed, searched and read, and nothing else.

The one asking is a model that also reads text written by strangers, so whatever it asks for, it
only gets files found by ``_walk``: inside the folder, no links, no secrets, nothing ignored by git.
"""

from __future__ import annotations

import os
import re
import stat
import time
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

from deskpilot.core.secret_files import holds_secrets

MAX_FILES = 20_000
_MAX_BYTES = 2_000_000
_SEARCH_SECONDS = 10.0
#: What one look may show. Code takes about one token per 3 characters.
_SHOWN_CHARS = 7000
_SHOWN_LINES = 160
_LINE_CHARS = 220
_HITS = 40
_HITS_PER_FILE = 6
_MAP_CHARS = 2500

#: Installed or generated, also when no .gitignore says so.
_SKIPPED_FOLDERS = frozenset({
    ".git", ".hg", ".svn", "node_modules", "bower_components", ".venv", "venv", "site-packages", "__pycache__", ".tox", ".nox",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", ".gradle", ".idea", ".next", ".nuxt", ".terraform", ".dart_tool", "Pods"})
_LANGUAGES = {
    ".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript",
    ".java": "Java", ".kt": "Kotlin", ".go": "Go", ".rs": "Rust", ".c": "C", ".h": "C/C++", ".cpp": "C++", ".cc": "C++",
    ".hpp": "C++", ".cs": "C#", ".php": "PHP", ".rb": "Ruby", ".swift": "Swift", ".dart": "Dart", ".vue": "Vue",
    ".svelte": "Svelte", ".sh": "Shell", ".ps1": "PowerShell", ".sql": "SQL", ".html": "HTML", ".css": "CSS", ".scss": "CSS",
    ".ino": "Arduino", ".r": "R", ".jl": "Julia", ".lua": "Lua", ".scala": "Scala", ".ex": "Elixir", ".m": "MATLAB/Obj-C",
    ".ipynb": "Notebook"}
_START = re.compile(
    r"(readme(\.\w+)?|package\.json|pyproject\.toml|cargo\.toml|go\.mod|pom\.xml|build\.gradle(\.kts)?|composer\.json|"
    r"pubspec\.yaml|makefile|dockerfile|(__)?main(__)?\.\w+|manage\.py|app\.\w+|index\.\w+|program\.cs)$", re.I)


class ProjectError(Exception):
    """The folder cannot be used; the message is shown to the user ("English / عربي")."""


@dataclass(frozen=True)
class Overview:
    name: str
    files: int
    languages: tuple[tuple[str, int], ...]
    start: tuple[str, ...]
    #: there are more files than are looked at
    more: bool = False


@dataclass(frozen=True)
class Found:
    """What one look gave: the text for the model, and which lines of which file it shows."""

    text: str
    count: int = 0
    lines: dict[str, set[int]] = field(default_factory=dict)


class Project:
    """Lists the files once; what is in them is read when asked for."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder.expanduser().resolve()
        if not self.folder.is_dir():
            raise ProjectError(f"{self.folder.name}: the folder is not there / المجلد غير موجود")
        self.files: tuple[str, ...] = ()
        self.more = False
        self.refresh()
        if not self.files:
            raise ProjectError(f"{self.folder.name}: no files to read here / لا ملفات تُقرأ هنا")

    def refresh(self) -> None:
        found: list[str] = []
        self.more = False
        for name in _walk(self.folder):
            if len(found) >= MAX_FILES:
                self.more = True
                break
            found.append(name)
        self.files = tuple(sorted(found))
        self._known = frozenset(self.files)

    # ------------------------------------------------------------ about it

    def overview(self) -> Overview:
        languages = Counter(_LANGUAGES[end] for name in self.files if (end := Path(name).suffix.lower()) in _LANGUAGES)
        start = [name for name in self.files if name.count("/") <= 3 and _START.match(name.rsplit("/", 1)[-1])]
        start.sort(key=lambda name: (name.count("/"), "readme" not in name.lower(), name))
        return Overview(self.folder.name, len(self.files), tuple(languages.most_common(4)), tuple(start[:5]), self.more)

    def folder_map(self) -> str:
        """Folders with their number of files, upper and full ones first, for the model to find its way."""
        counts = Counter(name.rsplit("/", 1)[0] + "/" for name in self.files if "/" in name)
        lines = [name for name in self.files if "/" not in name][:30]
        lines += [f"{folder} ({n})" for folder, n in sorted(
            counts.items(), key=lambda item: (item[0].count("/"), -item[1], item[0]))]
        return _fitting(lines, _MAP_CHARS, "… more folders, see list_files")

    # ------------------------------------------------------------ looks

    def list_files(self, path: str = "") -> Found:
        names = self._below(path)
        if not names:
            return Found(f"There is nothing at {path!r}.")
        return Found(_fitting(names, _SHOWN_CHARS, f"… {len(names)} files in all; list a folder below this one"), len(names))

    def search(self, text: str, path: str = "") -> Found:
        """Lines that hold the words. ``a|b`` finds either, ``a.*b`` both in this order."""
        wanted = _alternatives(text)
        if not wanted:
            return Found("Search for a word or a name.")
        names = self._below(path)
        if not names:
            return Found(f"There is nothing at {path!r}.")
        shown = [f"{name} (file name)" for name in names if _holds(name.lower(), wanted)][:_HITS_PER_FILE]
        count, late, end = len(shown), False, time.monotonic() + _SEARCH_SECONDS
        lines: dict[str, set[int]] = {}
        for name in names:
            if time.monotonic() > end:
                late = True
                break
            for number, line in enumerate(self._lines(name) or (), start=1):
                if not _holds(line.lower(), wanted):
                    continue
                count += 1
                seen = lines.get(name, set())
                if len(shown) < _HITS and len(seen) < _HITS_PER_FILE:
                    lines.setdefault(name, seen).add(number)
                    shown.append(f"{name}:{number}: {line.strip()[:_LINE_CHARS]}")
        if not count:
            return Found("Nothing found. Try other or shorter words." + (" Not all files were searched." if late else ""))
        rest = f"… {count} in all; use rarer words or a path" if count > len(shown) else ""
        rest += " Not all files were searched; give a path." if late else ""
        return Found("\n".join([*shown, *([rest.strip()] if rest else [])]), count, lines)

    def read(self, path: str, start: int = 1) -> Found:
        name = self._name_of(path)
        if name not in self._known:
            alike = [known for known in self.files if known.endswith("/" + name.rsplit("/", 1)[-1])][:5] if name else []
            return Found(f"There is no file {path!r}." + (f" Did you mean: {', '.join(alike)}" if alike else ""))
        lines = self._lines(name)
        if lines is None:
            return Found(f"{name} is not a text file, or too large.")
        start = max(1, start)
        if start > len(lines):
            return Found(f"{name} has only {len(lines)} lines.")
        shown, size = [f"{name} ({len(lines)} lines)"], 0
        number = start
        while number <= len(lines) and number < start + _SHOWN_LINES and size < _SHOWN_CHARS:
            shown.append(f"{number}: {lines[number - 1][:_LINE_CHARS]}")
            size += len(shown[-1])
            number += 1
        if number <= len(lines):
            shown.append(f"… goes on: read again with start={number}")
        return Found("\n".join(shown), number - start, {name: set(range(start, number))})

    # ------------------------------------------------------------ inside

    def _name_of(self, path: str) -> str:
        name = path.strip().replace("\\", "/")
        while name.startswith("./"):
            name = name[2:]
        return "" if name in (".", "/") else name

    def _below(self, path: str) -> list[str]:
        name = self._name_of(path).rstrip("/")
        if not name:
            return list(self.files)
        return [known for known in self.files if known == name or known.startswith(name + "/")]

    def _lines(self, name: str) -> list[str] | None:
        """Lines of a known file; None if it is no text."""
        path = self.folder / name
        try:
            if path.resolve() != path:  # it, or a folder above it, became a link meanwhile
                return None
            info = path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_BYTES:
                return None
            data = path.read_bytes()
        except OSError:
            return None
        text = _decoded(data)
        return None if text is None else text.replace("\r\n", "\n").removesuffix("\n").split("\n")


def _decoded(data: bytes) -> str | None:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    if b"\0" in data[:8000]:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1256", "replace")


def _fitting(lines: list[str], limit: int, rest: str) -> str:
    kept, size = [], 0
    for line in lines:
        size += len(line) + 1
        if size > limit:
            return "\n".join([*kept, rest])
        kept.append(line)
    return "\n".join(kept)


# ---------------------------------------------------------------- search patterns

#: Models write regular expressions. Run as such, one like (a+)+$ would never end, so only "or" and
#: "then" are kept, and the rest is looked for as plain text.
_GAP = re.compile(r"\.[*+]\??|\\[sSwWdDbB][*+?]?|\s+")


def _alternatives(pattern: str) -> list[list[str]]:
    found = []
    for part in re.split(r"(?<!\\)\|", pattern[:500].lower()):
        plain = _GAP.sub("\0", part.strip().removeprefix("^").removeprefix("(?i)"))
        if plain.endswith("$"):
            plain = plain[:-1]
        plain = re.sub(r"\\(.)", r"\1", plain)
        if pieces := [piece for piece in plain.split("\0") if piece]:
            found.append(pieces)
    return found


def _holds(line: str, wanted: list[list[str]]) -> bool:
    for pieces in wanted:
        at = 0
        for piece in pieces:
            at = line.find(piece, at)
            if at < 0:
                break
            at += len(piece)
        else:
            return True
    return False


# ---------------------------------------------------------------- which files

@dataclass(frozen=True)
class _Rule:
    """One line of a .gitignore, for paths below ``base``."""

    base: Path
    parts: tuple[str, ...]
    keeps: bool
    folders_only: bool

    def matches(self, path: Path, is_folder: bool) -> bool:
        if self.folders_only and not is_folder:
            return False
        return _match(self.parts, path.relative_to(self.base).parts)


def _match(pattern: tuple[str, ...], parts: tuple[str, ...]) -> bool:
    if not pattern:
        return not parts
    if pattern[0] == "**":
        if len(pattern) == 1:
            return bool(parts)
        return any(_match(pattern[1:], parts[i:]) for i in range(len(parts)))
    return bool(parts) and fnmatchcase(parts[0], pattern[0]) and _match(pattern[1:], parts[1:])


def _rules(file: Path, base: Path) -> list[_Rule]:
    try:
        if file.is_symlink() or file.stat().st_size > 200_000:
            return []
        lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    found = []
    for line in lines:
        line = line.rstrip()
        if not line or line.startswith("#"):
            continue
        if keeps := line.startswith("!"):
            line = line[1:]
        line = line.removeprefix("\\")
        parts = tuple(part for part in line.split("/") if part)
        if not parts:
            continue
        if "/" not in line.rstrip("/"):  # a name alone counts at any depth
            parts = ("**", *parts)
        found.append(_Rule(base, parts, keeps, line.endswith("/")))
    return found


def _rules_above(folder: Path) -> list[_Rule]:
    """Rules of the repository that the folder is a part of."""
    root = next((above for above in (folder, *folder.parents) if (above / ".git").exists()), None)
    if root is None:
        return []
    found = _rules(root / ".git" / "info" / "exclude", root)
    for above in reversed(folder.parents):
        if above == root or root in above.parents:
            found += _rules(above / ".gitignore", above)
    return found


def _walk(folder: Path) -> Iterator[str]:
    """Names of the files that may be read, relative to the folder, with "/"."""
    waiting = [(folder, _rules_above(folder))]
    while waiting:
        here, rules = waiting.pop()
        rules = rules + _rules(here / ".gitignore", here)
        try:
            entries = sorted(os.scandir(here), key=lambda entry: entry.name)
        except OSError:
            continue
        for entry in entries:
            if entry.is_symlink() or not entry.name.isprintable():
                continue
            path, is_folder = here / entry.name, entry.is_dir(follow_symlinks=False)
            last = next((rule for rule in reversed(rules) if rule.matches(path, is_folder)), None)
            if last is not None and not last.keeps:
                continue
            if is_folder:
                if entry.name not in _SKIPPED_FOLDERS:
                    waiting.append((path, rules))
            elif entry.is_file(follow_symlinks=False) and not holds_secrets(entry.name):
                yield path.relative_to(folder).as_posix()

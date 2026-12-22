"""The vector store: what each passage means, as numbers, kept in one SQLite file.

Vectors come from a local embedding model. They are found by the text they stand for, so a file
that was read again only needs vectors for the passages that really changed. Search compares the
question with every passage; for a personal library that takes milliseconds and is exact.
"""

from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
from collections.abc import Iterable, Sequence
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)


class VectorStore:
    """Vectors of length 1 by text. Without a path they live in memory only."""

    def __init__(self, path: Path | None = None, model: str = "") -> None:
        self._model = model
        self._known: dict[bytes, np.ndarray] = {}
        self._db: sqlite3.Connection | None = None
        if path is not None:
            try:
                self._db = self._open(path)
            except sqlite3.DatabaseError as exc:
                log.warning("the vector store is damaged and starts empty: %s", exc)
                path.unlink(missing_ok=True)  # only a cache: everything in it can be computed again
                self._db = self._open(path)

    def _open(self, path: Path) -> sqlite3.Connection:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.close(os.open(path, os.O_RDWR | os.O_CREAT, 0o600))
        db = sqlite3.connect(path)
        # A removed document must be gone from the file as well, not only from the list.
        db.execute("PRAGMA secure_delete = ON")
        db.execute("CREATE TABLE IF NOT EXISTS vectors (key BLOB PRIMARY KEY, vector BLOB NOT NULL) WITHOUT ROWID")
        self._known = {key: np.frombuffer(vector, np.float16).astype(np.float32)
                       for key, vector in db.execute("SELECT key, vector FROM vectors")}
        return db

    def __len__(self) -> int:
        return len(self._known)

    def _key(self, text: str) -> bytes:
        return hashlib.sha256(f"{self._model}\0{text}".encode()).digest()[:16]

    def missing(self, texts: Iterable[str]) -> list[str]:
        return [text for text in dict.fromkeys(texts) if self._key(text) not in self._known]

    def put(self, texts: Sequence[str], vectors: Sequence[Sequence[float]]) -> None:
        rows = []
        for text, values in zip(texts, vectors, strict=True):
            vector = np.asarray(values, np.float32)
            vector = (vector / (float(np.linalg.norm(vector)) or 1.0)).astype(np.float16)
            self._known[self._key(text)] = vector.astype(np.float32)
            rows.append((self._key(text), vector.tobytes()))
        self._write("INSERT OR REPLACE INTO vectors VALUES (?, ?)", rows)

    def keep_only(self, texts: Iterable[str]) -> None:
        """Forget the vectors of every other text."""
        wanted = {self._key(text) for text in texts}
        gone = [key for key in self._known if key not in wanted]
        for key in gone:
            del self._known[key]
        self._write("DELETE FROM vectors WHERE key = ?", [(key,) for key in gone])

    def matrix(self, texts: Sequence[str]) -> np.ndarray:
        """One row per text; all of them must be known."""
        return np.stack([self._known[self._key(text)] for text in texts])

    def _write(self, statement: str, rows: list[tuple]) -> None:
        if self._db is None or not rows:
            return
        try:
            with self._db:
                self._db.executemany(statement, rows)
        except sqlite3.Error as exc:
            log.warning("vectors are usable now but could not be kept: %s", exc)

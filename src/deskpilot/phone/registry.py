"""The phones that may ask, and the code that links a new one."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from deskpilot.phone.private import write_private

log = logging.getLogger(__name__)

CODE_SECONDS = 300
_NAME_LENGTH = 40


@dataclass(frozen=True)
class Phone:
    id: str
    name: str
    #: SHA-256 of its token; the token itself is only on the phone
    token_hash: str
    #: date it was linked
    since: str


class Registry:
    """Kept in a file of its own: ``profile.json`` is rewritten by windows that know nothing of phones."""

    def __init__(self, folder: Path, clock: Callable[[], float] = time.time) -> None:
        self._path = folder / "phones.json"
        self._clock = clock
        self._code, self._code_ends = "", 0.0
        self._enabled, self._phones = self._load()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, on: bool) -> None:
        self._enabled = on
        self._save()

    @property
    def phones(self) -> tuple[Phone, ...]:
        return self._phones

    def new_code(self) -> str:
        """A code for the next phone. The code before it no longer counts."""
        self._code, self._code_ends = secrets.token_urlsafe(16), self._clock() + CODE_SECONDS
        return self._code

    def end_code(self) -> None:
        self._code = ""

    def pair(self, code: str, name: str) -> tuple[Phone, str] | None:
        """Link a phone: (phone, its token), or None if the code is wrong, used or too old."""
        if not self._code or self._clock() > self._code_ends or not _same(code, self._code):
            return None
        self.end_code()
        token = secrets.token_urlsafe(32)
        since = datetime.fromtimestamp(self._clock()).date().isoformat()
        phone = Phone(secrets.token_hex(8), _clean(name), _hash(token), since)
        self._phones = (*self._phones, phone)
        self._save()
        return phone, token

    def find(self, token: str) -> Phone | None:
        given = _hash(token)
        return next((phone for phone in self._phones if _same(given, phone.token_hash)), None)

    def remove(self, phone_id: str) -> None:
        self._phones = tuple(phone for phone in self._phones if phone.id != phone_id)
        self._save()

    def _load(self) -> tuple[bool, tuple[Phone, ...]]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            phones = tuple(Phone(**{key: str(value) for key, value in entry.items()}) for entry in data["phones"])
            return data["enabled"] is True, phones
        except FileNotFoundError:
            return False, ()
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            log.warning("ignoring the list of phones: %s", type(exc).__name__)
            return False, ()

    def _save(self) -> None:
        data = {"enabled": self._enabled, "phones": [asdict(phone) for phone in self._phones]}
        write_private(self._path, json.dumps(data, ensure_ascii=False, indent=1).encode())


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _same(given: str, known: str) -> bool:
    return hmac.compare_digest(given.encode(), known.encode())


def _clean(name: str) -> str:
    return "".join(char for char in name if char.isprintable()).strip()[:_NAME_LENGTH] or "Android"

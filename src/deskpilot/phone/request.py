"""What a phone sends, checked before anything else sees it."""

from __future__ import annotations

import base64
import io
import json
import wave
from typing import Any

from deskpilot.core.phone import PhoneProblem, PhoneQuestion

MAX_TEXT = 8000
_RATE = 16000
#: Two minutes, and a little for a phone that stops late.
_MAX_SECONDS = 121


class BadRequest(ValueError):
    pass


def read_json(body: bytes) -> dict[str, Any]:
    try:
        data = json.loads(body)
    except (ValueError, RecursionError) as exc:
        raise BadRequest from exc
    if not isinstance(data, dict):
        raise BadRequest
    return data


def text_of(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise BadRequest
    return value


def read_question(body: bytes) -> PhoneQuestion:
    """Raises BadRequest, or PhoneProblem for a recording that cannot be heard. Slow for large bodies."""
    data = read_json(body)
    text, wav, photo = text_of(data, "text").strip(), _bytes_of(data, "audio"), _bytes_of(data, "photo")
    documents = data.get("documents", False)
    if (not text and wav is None) or len(text) > MAX_TEXT or not isinstance(documents, bool):
        raise BadRequest
    if wav is not None and not _can_be_heard(wav):
        raise PhoneProblem("bad_audio", "this recording cannot be read / تعذرت قراءة التسجيل")
    return PhoneQuestion(text, wav, photo, documents, _history_of(data))


def _bytes_of(data: dict[str, Any], key: str) -> bytes | None:
    encoded = text_of(data, key)
    if not encoded:
        return None
    try:
        return base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise BadRequest from exc


def _history_of(data: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    pairs = data.get("history") or []
    if not isinstance(pairs, list):
        raise BadRequest
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(part, str) for part in pair):
            raise BadRequest
    return tuple((asked, answered) for asked, answered in pairs)


def _can_be_heard(wav: bytes) -> bool:
    try:
        with wave.open(io.BytesIO(wav)) as reader:
            kind = (reader.getnchannels(), reader.getsampwidth(), reader.getframerate())
            return kind == (1, 2, _RATE) and 0 < reader.getnframes() <= _MAX_SECONDS * _RATE
    except (wave.Error, EOFError, ValueError):
        return False

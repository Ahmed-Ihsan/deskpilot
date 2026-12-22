"""Questions as audio: synthetic English, or recordings of a real person.

Recordings are looked up as ``<folder>/<scene>-<turn>.wav`` and never committed (``*.wav`` is
git-ignored). espeak-ng is robotic and drops most Arabic vowels, so Arabic is only measured on
recordings.
"""

from __future__ import annotations

import io
import re
import subprocess
import wave
from pathlib import Path

ESPEAK_SPEEDS = {"en-us": 150, "en-gb": 145}


def spoken_form(question: str) -> str:
    """How a person says it: "low_stock" as "low stock"."""
    return re.sub(r"[_*`]", " ", question)


def synthesize(question: str, voice: str) -> bytes:
    speech = subprocess.run(
        ["espeak-ng", "-v", voice, "-s", str(ESPEAK_SPEEDS.get(voice, 150)), "--stdout", spoken_form(question)],
        capture_output=True, check=True).stdout
    return subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", "-", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", "-f", "wav",
         "-bitexact", "-"], input=speech, capture_output=True, check=True).stdout


def fix_header(wav: bytes) -> bytes:
    """ffmpeg cannot seek in a pipe and leaves the data size open; write it properly."""
    data = wav[wav.index(b"data") + 8 :]
    out = io.BytesIO()
    with wave.open(out, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(16000)
        writer.writeframes(data[: len(data) // 2 * 2])
    return out.getvalue()


def question_audio(scene: str, turn: str, question: str, source: str) -> bytes | None:
    """``source``: an espeak voice, or a folder of recordings. None if there is no audio for it."""
    if source in ESPEAK_SPEEDS:
        return fix_header(synthesize(question, source)) if question.isascii() else None
    path = Path(source) / f"{scene}-{turn}.wav"
    return path.read_bytes() if path.exists() else None


def duration(wav: bytes) -> float:
    with wave.open(io.BytesIO(wav)) as reader:
        return reader.getnframes() / reader.getframerate()

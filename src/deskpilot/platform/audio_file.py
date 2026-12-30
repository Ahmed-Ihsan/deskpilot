"""Recordings of any common format as short pieces of speech for the model."""

from __future__ import annotations

import asyncio
import ctypes
import io
import logging
import sys
import wave
from pathlib import Path

import numpy as np

from deskpilot.core.documents import DocumentError

log = logging.getLogger(__name__)

RATE = 16_000
#: The model hears at most half a minute at once.
PIECE_S = 28.0
#: Look for a pause in the last seconds of a piece, so words are not cut in two.
_SEARCH_S = 6.0
_FRAME_S = 0.05
MAX_HOURS = 4


def cut(samples: np.ndarray, rate: int = RATE) -> list[bytes]:
    """WAV pieces of at most ``PIECE_S``, cut where it is quietest."""
    pieces, at = [], 0
    longest, search, frame = int(PIECE_S * rate), int(_SEARCH_S * rate), int(_FRAME_S * rate)
    while at < len(samples):
        end = min(len(samples), at + longest)
        if end < len(samples):
            window = samples[end - search : end].astype(np.float64)
            window = window[: len(window) // frame * frame].reshape(-1, frame)
            end = end - search + int(np.argmin((window**2).mean(axis=1))) * frame + frame // 2
        pieces.append(_wav(samples[at:end], rate))
        at = end
    return pieces


def _wav(samples: np.ndarray, rate: int) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(samples.astype("<i2").tobytes())
    return out.getvalue()


async def read_audio(path: Path) -> list[bytes]:
    """The recording in pieces. Qt decodes it, with what every system brings for that."""
    samples = await _decode(path)
    if not len(samples):
        raise DocumentError(f"{path.name}: the recording is empty / التسجيل فارغ")
    return await asyncio.to_thread(cut, samples)


def _load_conda_kerberos() -> None:
    """With conda's Python, Qt's network library takes Kerberos from the system but its parts from conda, and
    the import fails. Once conda's own is loaded, Qt uses that one."""
    base = Path(sys.base_prefix)
    library = base / "lib" / "libgssapi_krb5.so.2"
    if sys.platform != "linux" or not (base / "conda-meta").is_dir() or not library.exists():
        return
    try:
        ctypes.CDLL(str(library))
    except OSError as exc:
        log.debug("conda's Kerberos did not load: %s", exc)


async def _decode(path: Path) -> np.ndarray:
    from PySide6.QtCore import QUrl

    _load_conda_kerberos()
    from PySide6.QtMultimedia import QAudioDecoder, QAudioFormat

    if not path.is_file():
        raise DocumentError(f"{path.name}: the file is gone / الملف غير موجود")
    done: asyncio.Future[None] = asyncio.get_running_loop().create_future()
    parts: list[np.ndarray] = []
    wanted = QAudioFormat()
    wanted.setSampleRate(RATE)
    wanted.setChannelCount(1)
    wanted.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    decoder = QAudioDecoder()
    decoder.setAudioFormat(wanted)
    decoder.setSource(QUrl.fromLocalFile(str(path)))
    count = 0

    def fail(message: str) -> None:
        if not done.done():
            done.set_exception(DocumentError(f"{path.name}: {message}"))

    def take() -> None:
        nonlocal count
        buffer = decoder.read()
        if not buffer.isValid():
            return
        part = np.frombuffer(bytes(buffer.constData()), dtype="<i2").copy()
        parts.append(part)
        count += len(part)
        if count > MAX_HOURS * 3600 * RATE:
            decoder.stop()
            fail(f"longer than {MAX_HOURS} hours / أطول من {MAX_HOURS} ساعات")

    decoder.bufferReady.connect(take)
    decoder.finished.connect(lambda: done.done() or done.set_result(None))
    decoder.error.connect(lambda *_: fail("this recording cannot be opened / لا يمكن فتح هذا التسجيل"))
    decoder.start()
    try:
        await done
    finally:
        decoder.stop()
    return np.concatenate(parts) if parts else np.zeros(0, dtype="<i2")

"""Push-to-talk microphone capture.

Audio is buffered in memory only and returned as a complete WAV file
(16-bit PCM). Nothing is ever written to disk.
"""

from __future__ import annotations

import io
import threading
import wave
from collections.abc import Callable
from typing import Any

import numpy as np

_SAMPLE_WIDTH_BYTES = 2  # int16
_MIN_SECONDS = 0.25  # shorter recordings are treated as accidental taps


class MicUnavailable(RuntimeError):
    """The microphone cannot be opened (missing device, PortAudio error, ...)."""


def mic_available() -> bool:
    """Return True if sounddevice reports a usable default input device."""
    try:
        import sounddevice

        device = sounddevice.query_devices(kind="input")
    except Exception:  # noqa: BLE001 - PortAudio can raise almost anything
        return False
    return bool(device)


def _default_stream_factory(**kwargs: Any) -> Any:
    import sounddevice  # lazy: importing this module must work without PortAudio

    return sounddevice.InputStream(**kwargs)


class PushToTalkRecorder:
    """Records from the microphone between ``start()`` and ``stop()``."""

    def __init__(
        self,
        samplerate: int = 16000,
        channels: int = 1,
        max_seconds: float = 30.0,
        stream_factory: Callable[..., Any] | None = None,
    ) -> None:
        self._samplerate = samplerate
        self._channels = channels
        self._max_frames = int(max_seconds * samplerate)
        self._stream_factory = stream_factory or _default_stream_factory
        self._lock = threading.Lock()
        self._stream: Any | None = None
        self._chunks: list[np.ndarray] = []
        self._frames = 0
        self._level = 0.0

    @property
    def level(self) -> float:
        """How loud the last moment was, from 0 (silence) to 1; for showing that it hears."""
        return self._level if self.is_recording else 0.0

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._stream is not None

    @property
    def duration(self) -> float:
        """Seconds of audio buffered so far."""
        with self._lock:
            return self._frames / self._samplerate

    def start(self) -> None:
        """Begin recording. No-op if already recording."""
        failed: Any | None = None
        error: Exception | None = None
        with self._lock:
            if self._stream is not None:
                return
            self._chunks = []
            self._frames = 0
            stream: Any | None = None
            try:
                stream = self._stream_factory(
                    samplerate=self._samplerate,
                    channels=self._channels,
                    dtype="int16",
                    callback=self._on_audio,
                )
                stream.start()
                self._stream = stream
            except Exception as exc:  # noqa: BLE001
                failed, error = stream, exc
        if error is not None:
            # Close outside the lock: PortAudio's stop() waits for a callback
            # that may itself be waiting for the lock.
            if failed is not None:
                self._close_quietly(failed)
            raise MicUnavailable(str(error)) from error

    def stop(self) -> bytes:
        """Stop recording and return a WAV file, or b"" if nothing usable."""
        chunks, frames = self._finish()
        if chunks is None or frames / self._samplerate < _MIN_SECONDS:
            return b""
        return self._encode_wav(chunks)

    def cancel(self) -> None:
        """Stop recording and discard everything captured."""
        self._finish()

    def _finish(self) -> tuple[list[np.ndarray] | None, int]:
        """Stop the stream and take the buffer. ``(None, 0)`` if not recording."""
        with self._lock:
            stream = self._stream
            if stream is None:
                return None, 0
            # Clearing the stream first makes late callbacks no-ops.
            self._stream = None
            chunks, frames = self._chunks, self._frames
            self._chunks, self._frames = [], 0
        self._close_quietly(stream)
        return chunks, frames

    @staticmethod
    def _close_quietly(stream: Any) -> None:
        try:
            stream.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            stream.close()
        except Exception:  # noqa: BLE001
            pass

    def _on_audio(self, indata: np.ndarray, frames: int, time: Any, status: Any) -> None:
        """PortAudio callback; runs on the audio thread."""
        with self._lock:
            # start() holds the lock until self._stream is set, so None here
            # always means "stopped".
            if self._stream is None:
                return
            remaining = self._max_frames - self._frames
            if remaining <= 0:
                return
            chunk = np.array(indata[:remaining], dtype=np.int16, copy=True)
            self._chunks.append(chunk)
            self._frames += len(chunk)
        self._level = _loudness(chunk)

    def _encode_wav(self, chunks: list[np.ndarray]) -> bytes:
        samples = np.concatenate(chunks).astype("<i2", copy=False)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            wav.setnchannels(self._channels)
            wav.setsampwidth(_SAMPLE_WIDTH_BYTES)
            wav.setframerate(self._samplerate)
            wav.writeframes(samples.tobytes())
        return buf.getvalue()


def _loudness(chunk: np.ndarray) -> float:
    """RMS level on a scale that spreads ordinary speech: -55 dBFS is 0, -15 dBFS is 1."""
    rms = float(np.sqrt(np.mean(chunk.astype(np.float64) ** 2))) if len(chunk) else 0.0
    decibels = 20 * np.log10(max(rms, 1.0) / 32768)
    return float(np.clip((decibels + 55) / 40, 0.0, 1.0))


def wav_duration(wav: bytes) -> float:
    """Duration in seconds of a WAV byte string (0.0 for b"")."""
    if not wav:
        return 0.0
    with wave.open(io.BytesIO(wav), "rb") as reader:
        return reader.getnframes() / reader.getframerate()

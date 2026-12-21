"""Tests for deskpilot.audio.capture (no real microphone required)."""

from __future__ import annotations

import io
import wave
from typing import Any

import numpy as np
import pytest

from deskpilot.audio import capture
from deskpilot.audio.capture import (
    MicUnavailable,
    PushToTalkRecorder,
    mic_available,
    wav_duration,
)

RATE = 16000


class FakeStream:
    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.callback = kwargs["callback"]
        self.channels = kwargs.get("channels", 1)
        self.calls: list[str] = []

    def start(self) -> None:
        self.calls.append("start")

    def stop(self) -> None:
        self.calls.append("stop")

    def close(self) -> None:
        self.calls.append("close")

    def feed(self, n_samples: int) -> None:
        data = np.ones((n_samples, self.channels), dtype=np.int16)
        self.callback(data, n_samples, None, None)


class Factory:
    """Stream factory that remembers every stream it created."""

    def __init__(self) -> None:
        self.streams: list[FakeStream] = []

    def __call__(self, **kwargs: Any) -> FakeStream:
        stream = FakeStream(**kwargs)
        self.streams.append(stream)
        return stream


@pytest.fixture
def factory() -> Factory:
    return Factory()


def make(factory: Factory, **kwargs: Any) -> PushToTalkRecorder:
    return PushToTalkRecorder(stream_factory=factory, **kwargs)


def test_wav_header_and_frames(factory: Factory) -> None:
    rec = make(factory)
    rec.start()
    assert rec.is_recording
    factory.streams[0].feed(4000)
    factory.streams[0].feed(4000)
    assert rec.duration == pytest.approx(0.5)

    data = rec.stop()

    assert data[:4] == b"RIFF"
    with wave.open(io.BytesIO(data), "rb") as w:
        assert w.getframerate() == 16000
        assert w.getnchannels() == 1
        assert w.getsampwidth() == 2
        assert w.getnframes() == 8000
        assert np.frombuffer(w.readframes(8000), dtype="<i2").sum() == 8000
    assert wav_duration(data) == pytest.approx(0.5)
    assert not rec.is_recording


def test_stream_created_with_expected_args(factory: Factory) -> None:
    rec = make(factory, samplerate=8000, channels=2)
    rec.start()
    kwargs = factory.streams[0].kwargs
    assert kwargs["samplerate"] == 8000
    assert kwargs["channels"] == 2
    assert kwargs["dtype"] == "int16"
    assert factory.streams[0].calls == ["start"]


def test_stereo_wav(factory: Factory) -> None:
    rec = make(factory, channels=2)
    rec.start()
    factory.streams[0].feed(8000)
    with wave.open(io.BytesIO(rec.stop()), "rb") as w:
        assert w.getnchannels() == 2
        assert w.getnframes() == 8000


def test_short_tap_returns_empty(factory: Factory) -> None:
    rec = make(factory)
    rec.start()
    factory.streams[0].feed(int(0.2 * RATE))
    assert rec.stop() == b""
    assert "close" in factory.streams[0].calls


def test_max_seconds_cap(factory: Factory) -> None:
    rec = make(factory, max_seconds=1.0)
    rec.start()
    stream = factory.streams[0]
    stream.feed(12000)
    stream.feed(12000)  # only 4000 more samples fit
    stream.feed(5000)  # dropped entirely
    assert rec.duration == pytest.approx(1.0)
    assert rec.is_recording  # stream is kept until stop()
    assert wav_duration(rec.stop()) == pytest.approx(1.0)


def test_start_twice_is_noop(factory: Factory) -> None:
    rec = make(factory)
    rec.start()
    factory.streams[0].feed(4000)
    rec.start()
    assert len(factory.streams) == 1
    assert rec.duration == pytest.approx(0.25)


def test_stop_without_start_returns_empty(factory: Factory) -> None:
    rec = make(factory)
    assert rec.stop() == b""
    assert factory.streams == []


def test_cancel_discards(factory: Factory) -> None:
    rec = make(factory)
    rec.start()
    factory.streams[0].feed(16000)
    rec.cancel()
    assert not rec.is_recording
    assert rec.duration == 0.0
    assert rec.stop() == b""
    assert factory.streams[0].calls[-2:] == ["stop", "close"]


def test_late_callback_after_stop_is_ignored(factory: Factory) -> None:
    rec = make(factory)
    rec.start()
    stream = factory.streams[0]
    stream.feed(8000)
    rec.stop()
    stream.feed(8000)
    assert rec.duration == 0.0


def test_restart_after_stop_starts_fresh(factory: Factory) -> None:
    rec = make(factory)
    rec.start()
    factory.streams[0].feed(8000)
    rec.stop()
    rec.start()
    factory.streams[1].feed(4000)
    assert wav_duration(rec.stop()) == pytest.approx(0.25)


def test_factory_raising_becomes_mic_unavailable() -> None:
    def boom(**_: Any) -> Any:
        raise OSError("no such device")

    rec = PushToTalkRecorder(stream_factory=boom)
    with pytest.raises(MicUnavailable, match="no such device"):
        rec.start()
    assert not rec.is_recording


def test_stream_start_raising_closes_stream() -> None:
    streams: list[FakeStream] = []

    class BadStream(FakeStream):
        def start(self) -> None:
            raise OSError("busy")

    def make_bad(**kwargs: Any) -> BadStream:
        s = BadStream(**kwargs)
        streams.append(s)
        return s

    rec = PushToTalkRecorder(stream_factory=make_bad)
    with pytest.raises(MicUnavailable, match="busy"):
        rec.start()
    assert "close" in streams[0].calls
    assert not rec.is_recording


def test_stream_closed_after_stop(factory: Factory) -> None:
    rec = make(factory)
    rec.start()
    factory.streams[0].feed(8000)
    rec.stop()
    assert factory.streams[0].calls == ["start", "stop", "close"]


def test_wav_duration_empty() -> None:
    assert wav_duration(b"") == 0.0


def test_mic_available_false_when_query_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    sounddevice = pytest.importorskip("sounddevice")

    def boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("PortAudio not found")

    monkeypatch.setattr(sounddevice, "query_devices", boom)
    assert mic_available() is False


def test_mic_available_true_with_default_input(monkeypatch: pytest.MonkeyPatch) -> None:
    sounddevice = pytest.importorskip("sounddevice")
    monkeypatch.setattr(sounddevice, "query_devices", lambda *a, **k: {"name": "mic"})
    assert mic_available() is True


def test_module_exports() -> None:
    assert capture.MicUnavailable is MicUnavailable
